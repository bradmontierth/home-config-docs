#!/usr/bin/env python3
"""Claude knowledge service for the voice assistant's `ask` intent (2026-11-20).

Replaces OpenRouter/GPT-5.4. Answers come from the `claude` CLI on the
household Claude subscription, the same way trainer_max and home-agent use it:
`claude -p --input-format stream-json --output-format stream-json`.

Why a host service: the orchestrator runs in Docker and has no CLI or login;
this runs as the pi user (systemd user unit) and listens on 127.0.0.1 only
(the orchestrator is host-networked).

    POST /ask   {"system": "<static system prompt>", "prompt": "<question>"}
        -> NDJSON stream, one object per line:
           {"t": "meta",  "model": ..., "warm": bool}
           {"t": "delta", "text": "..."}            (answer text as it arrives)
           {"t": "done",  "model": ..., "searches": n, "ms": ..., ...}
           {"t": "error", "error": "..."}           (nothing usable was produced)
    POST /vision {"system": "<static system prompt>", "prompt": "<text>",
                  "image_b64": "<base64>", "media_type": "image/jpeg"}
        -> one JSON object: {"ok": true, "text": ..., "model": ..., "ms": ...}
           or {"ok": false, "error": ...}. No tools. Own warm spare, so the
           doorbell (Node-RED Doorbell tab, 2026-11-29) never evicts the ask
           spare. Models: VISION_MODELS (Fable 5.2 low -> Haiku 5.5 low).
    POST /doorbell  same request and NDJSON stream as /ask, for the talking
        doorbell (doorbell_tts shim, 2026-12-16). No tools, short timeouts, and
        its own TWO warm spares: turns come seconds apart, and a visitor who
        resumes talking cancels one answer and starts the next at once.
        Models: DOORBELL_MODELS (Opus 5.5 low -> Haiku 5.5 low).
    GET  /health

Speed: one process per request, but pre-spawned. A SPARE process sits idle
with the system prompt already loaded; a request takes it and a new spare is
started at once. The spare needs the system prompt in advance, which is why
the prompt must be static (date, room and recent Q&A travel in the question).
The last system prompt seen is kept on disk so a restart warms up again.

Models: MODELS is tried in order. The next one is used only when a model
fails BEFORE any answer text (rate limit, error, process death, or nothing
within FIRST_TEXT_TIMEOUT_S); once text has streamed there is no retry.

Isolation per process: no settings sources (no CLAUDE.md, memory, hooks), no
MCP servers, WebSearch as the only tool, an empty working directory, no
session persistence.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("knowledge")

HOST = os.getenv("KNOWLEDGE_HOST", "127.0.0.1")
PORT = int(os.getenv("KNOWLEDGE_PORT", "8816"))
CLAUDE = os.getenv("CLAUDE_BIN", str(Path.home() / ".local/bin/claude"))
# model:effort, tried in order (benchmark 2026-12-21: Opus 5.6 low matched
# Fable 5.2 low on the facts and reached the spoken answer in about half the
# time, ~1.3 s vs ~3 s p50; it once skipped naming the source the question asked
# for, Fable never did. Fable 5.2 low is the fallback).
MODELS = [tuple(m.split(":")) for m in os.getenv(
    "KNOWLEDGE_MODELS", "claude-opus-5-6:low,claude-fable-5-2:low").split(",")]
STATE_DIR = Path(os.getenv("KNOWLEDGE_STATE_DIR",
                           str(Path.home() / ".cache/claude-knowledge")))
SPARE_MAX_AGE_S = float(os.getenv("KNOWLEDGE_SPARE_MAX_AGE_S", "1200"))
FIRST_TEXT_TIMEOUT_S = float(os.getenv("KNOWLEDGE_FIRST_TEXT_TIMEOUT_S", "45"))
TOTAL_TIMEOUT_S = float(os.getenv("KNOWLEDGE_TOTAL_TIMEOUT_S", "120"))
# Vision lane (doorbell): no tools, short timeouts (Node-RED gives up at 6.5 s
# and uses its local VLM, so a slow answer is worthless).
VISION_MODELS = [tuple(m.split(":")) for m in os.getenv(
    "VISION_MODELS", "claude-opus-5-6:low,claude-haiku-5-5:low").split(",")]
VISION_FIRST_TEXT_TIMEOUT_S = float(os.getenv("VISION_FIRST_TEXT_TIMEOUT_S", "5"))
VISION_TOTAL_TIMEOUT_S = float(os.getenv("VISION_TOTAL_TIMEOUT_S", "10"))

# Doorbell lane: a visitor is standing there, so give up fast (the shim then
# uses its local Qwen fallback).
DOORBELL_MODELS = [tuple(m.split(":")) for m in os.getenv(
    "DOORBELL_MODELS", "claude-opus-5-6:low,claude-haiku-5-5:low").split(",")]
DOORBELL_FIRST_TEXT_TIMEOUT_S = float(os.getenv("DOORBELL_FIRST_TEXT_TIMEOUT_S", "4"))
DOORBELL_TOTAL_TIMEOUT_S = float(os.getenv("DOORBELL_TOTAL_TIMEOUT_S", "8"))

CWD = STATE_DIR / "cwd"
PROMPT_FILE = STATE_DIR / "system-prompt.txt"


class Proc:
    """One `claude -p` stream-json process, good for exactly one question."""

    def __init__(self, model: str, effort: str, system: str, tools: str = "WebSearch",
                 first_timeout: float = FIRST_TEXT_TIMEOUT_S,
                 total_timeout: float = TOTAL_TIMEOUT_S):
        self.model, self.effort, self.system = model, effort, system
        self.first_timeout, self.total_timeout = first_timeout, total_timeout
        self.born = time.monotonic()
        cmd = [CLAUDE, "-p", "--input-format", "stream-json",
               "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--model", model, "--effort", effort,
               "--system-prompt", system, "--setting-sources", "",
               "--strict-mcp-config", "--tools", tools]
        if tools:
            cmd += ["--allowedTools", tools]
        cmd += ["--no-session-persistence"]
        self.proc = subprocess.Popen(cmd, cwd=str(CWD), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, bufsize=1)
        self.q: queue.Queue = queue.Queue()
        self.err: list[str] = []
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._pump_err, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            self.q.put(line)
        self.q.put(None)

    def _pump_err(self):
        for line in self.proc.stderr:
            self.err.append(line)
            del self.err[:-20]

    def alive(self) -> bool:
        return self.proc.poll() is None

    def age(self) -> float:
        return time.monotonic() - self.born

    def kill(self):
        try:
            self.proc.kill()
        except Exception:  # noqa: BLE001
            pass

    def run(self, prompt):
        """prompt: a string, or a list of content blocks (text/image)."""
        """Yield ("delta", text) ... then one ("done", stats) or ("error", msg)."""
        t0 = time.monotonic()
        try:
            self.proc.stdin.write(json.dumps(
                {"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
            self.proc.stdin.flush()
        except Exception as exc:  # noqa: BLE001
            yield "error", f"write failed: {exc}"
            return
        searches, got_text, first_ms = 0, False, None
        while True:
            waited = time.monotonic() - t0
            limit = self.total_timeout if got_text else self.first_timeout
            if waited >= limit:
                yield "error", f"timeout after {round(waited)}s (text={got_text})"
                return
            try:
                line = self.q.get(timeout=min(1.0, limit - waited))
            except queue.Empty:
                continue
            if line is None:
                yield "error", "process exited: " + "".join(self.err)[-300:].strip()
                return
            try:
                e = json.loads(line)
            except ValueError:
                continue
            kind = e.get("type")
            if kind == "stream_event":
                ev = e.get("event") or {}
                d = ev.get("delta") or {}
                if ev.get("type") == "content_block_delta" and d.get("type") == "text_delta":
                    if not got_text:
                        got_text = True
                        first_ms = round((time.monotonic() - t0) * 1000)
                    yield "delta", d.get("text", "")
            elif kind == "assistant":
                for b in (e.get("message") or {}).get("content") or []:
                    if b.get("type") in ("tool_use", "server_tool_use") and \
                            "search" in (b.get("name") or "").lower():
                        searches += 1
            elif kind == "result":
                if e.get("is_error") or e.get("subtype") != "success":
                    yield "error", f"{e.get('subtype')}: {str(e.get('result'))[:200]}"
                    return
                if not got_text:
                    # A result with no streamed text (e.g. a synthetic limit
                    # notice) is not an answer.
                    yield "error", f"no answer text: {str(e.get('result'))[:200]}"
                    return
                usage = e.get("usage") or {}
                yield "done", {
                    "model": self.model, "effort": self.effort, "searches": searches,
                    "first_text_ms": first_ms,
                    "ms": round((time.monotonic() - t0) * 1000),
                    "tokens": (usage.get("input_tokens") or 0)
                              + (usage.get("output_tokens") or 0)
                              + (usage.get("cache_read_input_tokens") or 0)
                              + (usage.get("cache_creation_input_tokens") or 0),
                    # What this would cost on the API; the subscription pays.
                    "notional_cost_usd": e.get("total_cost_usd"),
                }
                return


class Pool:
    """Warm spares of the primary model (one by default), re-armed after every take."""

    def __init__(self, models=None, prompt_file: Path = PROMPT_FILE, spares: int = 1,
                 **proc_kw):
        self.models = models or MODELS
        self.prompt_file = prompt_file
        self.want = spares
        self.proc_kw = proc_kw          # tools / timeouts passed to every Proc
        self.lock = threading.Lock()
        self.spares: list[Proc] = []    # oldest first
        self.system = prompt_file.read_text() if prompt_file.exists() else None
        self.stats = {"requests": 0, "warm_hits": 0, "fallbacks": 0, "errors": 0,
                      "last": None}
        if self.system:
            self._arm()
        threading.Thread(target=self._keeper, daemon=True).start()

    def _arm(self):
        """Top up the spares (lock held or startup). Never raises."""
        try:
            while len(self.spares) < self.want:
                model, effort = self.models[0]
                self.spares.append(Proc(model, effort, self.system, **self.proc_kw))
                log.info("spare armed: %s %s (%s)", model, effort, self.prompt_file.name)
        except Exception as exc:  # noqa: BLE001
            log.warning("spare spawn failed: %s", exc)

    def _drop(self, keep=lambda s: False):
        """Kill every spare that `keep` rejects (lock held)."""
        for s in self.spares:
            if not keep(s):
                s.kill()
        self.spares = [s for s in self.spares if keep(s)]

    def _keeper(self):
        while True:
            time.sleep(30)
            with self.lock:
                if not self.system:
                    continue
                self._drop(lambda s: s.alive() and s.age() <= SPARE_MAX_AGE_S)
                self._arm()

    def take(self, system: str) -> tuple[Proc, bool]:
        """A process for the primary model with this system prompt: the oldest
        warm spare when it matches, else a cold one. Re-arms either way."""
        with self.lock:
            if system != self.system:
                self.system = system
                self.prompt_file.write_text(system)
                self._drop()
                log.info("system prompt changed (%d chars) -> spares rebuilt", len(system))
            self._drop(lambda s: s.alive() and s.system == system)
            warm = bool(self.spares)
            s = self.spares.pop(0) if warm else self.new_proc(0, system)
            self._arm()
            return s, warm

    def kill_spares(self):
        self._drop()

    def new_proc(self, i: int, system: str) -> Proc:
        model, effort = self.models[i]
        return Proc(model, effort, system, **self.proc_kw)

    def health(self) -> dict:
        s = self.spares[0] if self.spares else None
        return {"models": [":".join(m) for m in self.models],
                "spare": None if s is None else {
                    "model": s.model, "alive": s.alive(), "age_s": round(s.age())},
                "spares": len(self.spares),
                "system_prompt_chars": len(self.system or ""), **self.stats}


POOL: Pool | None = None
VISION: Pool | None = None
DOORBELL: Pool | None = None


def answer(system: str, prompt, pool: Pool | None = None):
    """Yield wire events for one question, walking the pool's models on early failure."""
    pool = pool or POOL
    pool.stats["requests"] += 1
    t0 = time.monotonic()
    last_err = "no model configured"
    for i, (model, effort) in enumerate(pool.models):
        if i == 0:
            proc, warm = pool.take(system)
            pool.stats["warm_hits"] += int(warm)
        else:
            proc, warm = pool.new_proc(i, system), False
            pool.stats["fallbacks"] += 1
        yielded = False
        try:
            for kind, val in proc.run(prompt):
                if kind == "delta":
                    if not yielded:
                        yielded = True
                        yield {"t": "meta", "model": model, "effort": effort, "warm": warm,
                               "fallback": i > 0}
                    yield {"t": "delta", "text": val}
                elif kind == "done":
                    val.update(warm=warm, fallback=i > 0,
                               total_ms=round((time.monotonic() - t0) * 1000))
                    pool.stats["last"] = {**val, "at": time.time()}
                    log.info("answered: %s", val)
                    yield {"t": "done", **val}
                    return
                else:
                    last_err = f"{model}: {val}"
                    log.warning("model failed: %s (text streamed=%s)", last_err, yielded)
                    break
        finally:
            proc.kill()
        if yielded:
            break                   # text already went out: no second model
    pool.stats["errors"] += 1
    yield {"t": "error", "error": last_err}


def vision_answer(system: str, prompt: str, image_b64: str, media_type: str) -> dict:
    content = [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                           "data": image_b64}},
               {"type": "text", "text": prompt}]
    text, meta = [], {}
    for ev in answer(system, content, VISION):
        if ev["t"] == "delta":
            text.append(ev["text"])
        elif ev["t"] == "done":
            meta = {k: v for k, v in ev.items() if k != "t"}
        elif ev["t"] == "error":
            return {"ok": False, "error": ev["error"]}
    return {"ok": True, "text": "".join(text).strip(), **meta}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"       # close-delimited body = simple streaming

    def log_message(self, fmt, *args):  # quiet: our own log lines are enough
        pass

    def _json(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/health":
            return self._json(404, {"error": "not found"})
        self._json(200, {"ok": True, **POOL.health(), "vision": VISION.health(),
                         "doorbell": DOORBELL.health()})

    def do_POST(self):
        if self.path == "/vision":
            return self._vision()
        if self.path not in ("/ask", "/doorbell"):
            return self._json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            system, prompt = str(req["system"]).strip(), str(req["prompt"]).strip()
            if not system or not prompt:
                raise ValueError("empty system or prompt")
        except Exception as exc:  # noqa: BLE001
            return self._json(400, {"error": f"bad request: {exc}"})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        gen = answer(system, prompt, DOORBELL if self.path == "/doorbell" else POOL)
        try:
            for ev in gen:
                self.wfile.write((json.dumps(ev) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            log.info("client went away mid-answer")
        finally:
            gen.close()                 # kills the process if we stopped early


    def _vision(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            system = str(req["system"]).strip()
            prompt = str(req.get("prompt") or "Describe the image.").strip()
            image_b64 = str(req["image_b64"]).strip()
            media_type = str(req.get("media_type") or "image/jpeg")
            if not system or not image_b64:
                raise ValueError("empty system or image")
        except Exception as exc:  # noqa: BLE001
            return self._json(400, {"ok": False, "error": f"bad request: {exc}"})
        res = vision_answer(system, prompt, image_b64, media_type)
        self._json(200 if res["ok"] else 502, res)


def main():
    global POOL, VISION, DOORBELL
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    CWD.mkdir(parents=True, exist_ok=True)
    POOL = Pool()
    VISION = Pool(VISION_MODELS, STATE_DIR / "vision-system-prompt.txt", tools="",
                  first_timeout=VISION_FIRST_TEXT_TIMEOUT_S,
                  total_timeout=VISION_TOTAL_TIMEOUT_S)
    DOORBELL = Pool(DOORBELL_MODELS, STATE_DIR / "doorbell-system-prompt.txt", spares=2,
                    tools="", first_timeout=DOORBELL_FIRST_TEXT_TIMEOUT_S,
                    total_timeout=DOORBELL_TOTAL_TIMEOUT_S)

    def stop(*_):
        # Don't leave the idle spare behind (systemd would reap it with the
        # cgroup; a hand-started copy would not).
        for pool in (POOL, VISION, DOORBELL):
            if pool is not None:
                pool.kill_spares()
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log.info("knowledge service on %s:%s models=%s", HOST, PORT, MODELS)
    srv.serve_forever()


if __name__ == "__main__":
    main()
