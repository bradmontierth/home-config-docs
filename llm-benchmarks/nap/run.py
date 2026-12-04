#!/usr/bin/env python3
"""Run the frozen crib/nap vision benchmark against an OpenAI-compatible API.

Replays the exact crops Lookout's nap detector (lookout repo app/naps.py) sent the model,
with the same prompt, JSON schema, temperature 0 and 160-token limit. Each case is scored the
way production reads it: "child" = child_present and not adult_present.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import latency_summary, now_utc, result_path, run_metadata, write_json

# Kids' camera frames: kept out of git (and off the unauthenticated viewer).
DEFAULT_IMAGES = "/home/pi/llm-benchmarks-fixtures/nap-crib-v1"


def call_model(endpoint: str, model: str, prompt: str, image: bytes, req: dict[str, Any],
               schema: dict[str, Any], timeout: float) -> tuple[str, float, Any]:
    # Same message order and response_format as production ask(): image first, then text.
    payload = {
        "model": model, "temperature": req["temperature"], "max_tokens": req["max_tokens"],
        "response_format": {"type": "json_schema", "json_schema": {"name": "spot", "schema": schema}},
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image).decode()}},
            {"type": "text", "text": prompt}]}],
    }
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer not-used"})
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read())
    latency = (time.perf_counter() - started) * 1000
    return str(body["choices"][0]["message"].get("content") or "").strip(), latency, body.get("usage")


def parse(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("child_present"), bool) \
            or not isinstance(value.get("adult_present"), bool):
        return None
    return value


def rate(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    hit = sum(bool(r[key]) for r in rows)
    return {"n": len(rows), "count": hit, "rate": hit / len(rows) if rows else None}


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    empty = [r for r in rows if not r["expected_child"]]
    present = [r for r in rows if r["expected_child"]]
    by_path: dict[str, Any] = {}
    for path in ("thumb", "full"):
        e = [r for r in empty if r["path"] == path]
        p = [r for r in present if r["path"] == path]
        by_path[path] = {"empty_false_child": rate(e, "false_child"), "present_missed": rate(p, "missed")}
    hard = [r for r in rows if "production_false_positive" in r["tags"]]
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    latencies = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
    correct = sum(r["correct"] for r in rows)
    return {
        "cases": len(rows), "correct": correct, "accuracy": correct / len(rows) if rows else None,
        "invalid_or_error": sum(r["predicted_child"] is None for r in rows),
        # The two numbers that matter: false "child" on an empty crib seeds/keeps fake naps;
        # misses on a sleeping child lose real naps.
        "empty_false_child": rate(empty, "false_child"),
        "present_missed": rate(present, "missed"),
        "by_path": by_path,
        "production_false_positive_cases": {"n": len(hard), "still_wrong": sum(r["false_child"] for r in hard)},
        "per_group": {g: {"n": len(v), "correct": sum(r["correct"] for r in v)} for g, v in sorted(groups.items())},
        "latency": latency_summary(latencies),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default="http://192.168.10.187:8095/v1")
    parser.add_argument("--model", default="qwen3-next")
    parser.add_argument("--run-label", help="Human-readable model/run name for the HTML comparison viewer")
    parser.add_argument("--image-dir", default=DEFAULT_IMAGES)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--pause", type=float, default=1.0,
                        help="Seconds between calls so live voice/nap requests on a shared server can interleave")
    parser.add_argument("--output")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()

    cases = json.loads((HERE / "cases.json").read_text())
    template = (HERE / "prompt_template.txt").read_text().strip()
    spec = json.loads((HERE / "request.json").read_text())
    images = Path(args.image_dir)
    problems = []
    for case in cases:
        if case.get("truth_status") not in ("reviewed", "approved"):
            problems.append(f"{case['id']}: truth not reviewed")
        f = images / case["image"]
        if not f.is_file():
            problems.append(f"{case['id']}: missing {f}")
        elif hashlib.sha256(f.read_bytes()).hexdigest() != case["image_sha256"]:
            problems.append(f"{case['id']}: image hash mismatch")
    if problems:
        raise SystemExit("invalid nap fixture:\n  " + "\n  ".join(problems[:20]))
    if args.validate_only:
        print(f"validated {len(cases)} nap cases "
              f"({sum(not c['expected_child'] for c in cases)} empty, {sum(c['expected_child'] for c in cases)} child)")
        return 0

    result = run_metadata(benchmark="nap_crib", version="1.0.0", endpoint=args.endpoint,
                          model=args.model, cases=cases, prompt=template)
    result["run_label"] = args.run_label
    rows = []
    for index, case in enumerate(cases, 1):
        row = dict(case)
        prompt = template.replace("{what}", case["spot"]["what"])
        try:
            raw, latency, usage = call_model(args.endpoint, args.model, prompt, (images / case["image"]).read_bytes(),
                                             spec["request"], spec["answer_schema"], args.timeout)
            answer = parse(raw)
            row.update(raw_response=raw, answer=answer, latency_ms=round(latency, 1), usage=usage, error=None)
        except Exception as exc:
            answer = None
            row.update(raw_response=None, answer=None, latency_ms=None, usage=None, error=f"{type(exc).__name__}: {exc}")
        child = None if answer is None else bool(answer["child_present"] and not answer["adult_present"])
        row["predicted_child"] = child
        row["correct"] = child is not None and child == case["expected_child"]
        row["false_child"] = not case["expected_child"] and child is not False
        row["missed"] = case["expected_child"] and child is not True
        rows.append(row)
        time.sleep(args.pause)
        print(f'[{index:03}/{len(cases)}] {case["id"]}: child={child} {"ok" if row["correct"] else "WRONG"} {row["latency_ms"]} ms')

    result["finished_at"] = now_utc()
    result["request"] = spec["request"] | {"pause_s": args.pause}
    result["summary"] = score(rows)
    result["cases"] = rows
    path = result_path("nap", args.output)
    write_json(path, result)
    print(json.dumps(result["summary"], indent=2))
    print(f"result: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
