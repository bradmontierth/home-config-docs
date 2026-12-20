"""Keep every recording the orchestrator receives.

Satellites cap their own clips (80 commands) and the Echo Dot / Voice PE
bridges keep none at all, so before this, command audio from most rooms
existed only for the length of a request. Wake-model retraining and ASR
comparisons need all of it, joined to its `turns` row.

Layout under AUDIO_ARCHIVE_DIR (UTC dates and times):
    YYYY-MM-DD/<sat>/HHMMSS-mmm-<kind>-<turn_id or "none">.wav
    YYYY-MM-DD/index.jsonl     one line per file: what came back for it

Saving is fire-and-forget in a worker thread: a full disk or a bug here logs a
warning and never touches the turn. Nothing is ever pruned.
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import config

log = logging.getLogger("orchestrator.audio_archive")

_SAFE = re.compile(r"[^A-Za-z0-9_-]")
# What is worth keeping from each endpoint's reply for later joins and labels.
_FIELDS = ("turn_id", "verified", "score", "decode", "transcript", "command",
           "intent", "response", "ok", "silent", "suppressed", "winner",
           "yield", "rewake", "echo", "policy")
_INDEX_LOCK = threading.Lock()
_tasks: set[asyncio.Task] = set()


def _write(root: Path, wav: bytes, sat: str, kind: str, turn_id: str | None,
           params: dict, reply: dict | None, error: str | None) -> Path:
    now = datetime.now(timezone.utc)
    day = root / now.strftime("%Y-%m-%d")
    folder = day / (_SAFE.sub("_", sat or "unknown") or "unknown")
    folder.mkdir(parents=True, exist_ok=True)
    name = (f"{now.strftime('%H%M%S')}-{now.microsecond // 1000:03d}-{kind}-"
            f"{_SAFE.sub('_', turn_id or 'none')}.wav")
    path = folder / name
    n = 1
    while path.exists():          # same millisecond, same room, same kind
        path = folder / name.replace(".wav", f"-{n}.wav")
        n += 1
    path.write_bytes(wav)
    entry = {"file": str(path.relative_to(root)), "at": now.isoformat(),
             "sat": sat, "kind": kind, "turn_id": turn_id, "bytes": len(wav),
             "params": params, "error": error,
             "reply": {k: reply[k] for k in _FIELDS
                       if isinstance(reply, dict) and k in reply}}
    with _INDEX_LOCK, open(day / "index.jsonl", "a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    return path


def keep(wav: bytes, sat: str | None, kind: str, turn_id: str | None = None,
         params: dict | None = None, reply: dict | None = None,
         error: str | None = None) -> None:
    """Schedule one recording to be saved. Returns at once; never raises."""
    if not config.AUDIO_ARCHIVE_DIR or not wav:
        return
    try:
        root = Path(config.AUDIO_ARCHIVE_DIR)
        task = asyncio.get_running_loop().create_task(asyncio.to_thread(
            _write, root, wav, sat or "unknown", kind, turn_id, params or {},
            reply, error))
        _tasks.add(task)
        task.add_done_callback(_done)
    except Exception as exc:  # noqa: BLE001 - never reaches the turn
        log.warning("audio archive %s/%s not scheduled: %r", sat, kind, exc)


def _done(task: asyncio.Task) -> None:
    _tasks.discard(task)
    if not task.cancelled() and task.exception() is not None:
        log.warning("audio archive write failed: %r", task.exception())


def archived(kind: str):
    """Decorate an endpoint whose first argument is the Request carrying a WAV
    body. The reply (or the exception's name) is recorded with the audio."""
    def deco(fn):
        @functools.wraps(fn)
        async def endpoint(*args, **kwargs):
            request = kwargs.get("request", args[0] if args else None)
            reply = error = None
            try:
                reply = await fn(*args, **kwargs)
                return reply
            except BaseException as exc:
                error = type(exc).__name__
                raise
            finally:
                try:
                    wav = await request.body()
                    params = {k: v for k, v in kwargs.items()
                              if k != "request" and v is not None}
                    turn_id = (reply.get("turn_id") if isinstance(reply, dict)
                               else None) or kwargs.get("turn_id")
                    keep(wav, kwargs.get("sat"), kind, turn_id, params, reply,
                         error)
                except Exception as exc:  # noqa: BLE001
                    log.warning("audio archive %s skipped: %r", kind, exc)
        # app.py postpones annotations, and FastAPI resolves string hints in
        # the globals of the function it is handed, which would be this
        # module's. Hand it the route's signature already resolved.
        endpoint.__signature__ = inspect.signature(fn, eval_str=True)
        return endpoint
    return deco
