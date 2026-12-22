import asyncio
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field


APP_NAME = "home-agent-runner"
DEFAULT_HOME_CONFIG = Path(os.environ.get("HOME_AGENT_HOME_CONFIG", "/home/pi/home_config"))
DEFAULT_SESSION_ROOT = Path(
    os.environ.get("HOME_AGENT_SESSION_ROOT", str(DEFAULT_HOME_CONFIG / "home-agent" / "sessions"))
)
CODEX_BIN = os.environ.get("HOME_AGENT_CODEX_BIN", "codex")
CODEX_MODEL = os.environ.get("HOME_AGENT_CODEX_MODEL")
CODEX_SANDBOX = os.environ.get("HOME_AGENT_CODEX_SANDBOX", "workspace-write")
CODEX_APPROVALS = os.environ.get("HOME_AGENT_CODEX_APPROVALS", "never")
CODEX_DANGER_BYPASS = os.environ.get("HOME_AGENT_CODEX_DANGER_BYPASS", "0") == "1"
CODEX_MODE = os.environ.get("HOME_AGENT_CODEX_MODE", "exec")
CODEX_REASONING_EFFORT = os.environ.get("HOME_AGENT_CODEX_REASONING_EFFORT", "medium")
CODEX_ACCOUNTS_ROOT = Path(
    os.environ.get("HOME_AGENT_CODEX_ACCOUNTS_ROOT", "/home/pi/cecret_lake/home-agent/codex-accounts")
)
CODEX_ACCOUNTS = os.environ.get(
    "HOME_AGENT_CODEX_ACCOUNTS",
    "account1:Account 1,account2:Account 2,account3:Account 3,machine:Machine Login",
)
CODEX_DEFAULT_ACCOUNT = os.environ.get("HOME_AGENT_CODEX_DEFAULT_ACCOUNT", "account1")
CODEX_ACCOUNT_LABELS_PATH = Path(
    os.environ.get("HOME_AGENT_CODEX_ACCOUNT_LABELS", "/home/pi/cecret_lake/home-agent/codex-account-labels.json")
)
MACHINE_CODEX_ACCOUNT_ID = "machine"
ALLOWED_REASONING_EFFORTS = {"low", "medium", "high", "xhigh"}
ALLOWED_AGENTS = {"codex", "claude"}
CLAUDE_BIN = (
    os.environ.get("HOME_AGENT_CLAUDE_BIN")
    or shutil.which("claude")
    or "/home/pi/.local/bin/claude"
)
CLAUDE_MODELS = os.environ.get(
    "HOME_AGENT_CLAUDE_MODELS",
    "claude-opus-5-6:Opus 5.6,claude-sonnet-5-6:Sonnet 5.6,claude-haiku-5-5:Haiku 5.5",
)
# Model the picker marks as default when the CLI offers it, overriding the CLI's
# own default (2.1.354 still defaults to Opus 5.5). Matched against each entry's
# resolvedModel, ignoring any "[1m]" suffix. Empty = keep the CLI default.
CLAUDE_PREFERRED_DEFAULT = os.environ.get("HOME_AGENT_CLAUDE_PREFERRED_DEFAULT", "claude-opus-5-6").strip()
# How long a Claude session may sit idle waiting on background work (background
# Bash, Monitor, subagents, ScheduleWakeup) before the runner closes stdin and
# lets the CLI wind the session down. ScheduleWakeup can legitimately sleep up
# to 60 min, so keep this generous.
CLAUDE_WAIT_MAX_S = int(os.environ.get("HOME_AGENT_CLAUDE_WAIT_MAX_S", "3900"))
# How long a finished Claude turn keeps its process alive ("idle") so a
# follow-up goes down the live stdin instead of spawning `--resume`. A fresh
# `--resume` process rebuilds the conversation prefix (git status, memory
# index, CLAUDE.md) and any change there misses the whole prompt cache; a live
# process never rebuilds it. Just under the 1 h cache TTL: past that a live
# process saves nothing. 0 disables (close stdin at end of turn, as before).
CLAUDE_IDLE_KEEPALIVE_S = int(os.environ.get("HOME_AGENT_CLAUDE_IDLE_KEEPALIVE_S", "3300"))
# Each idle process holds a few hundred MB; the oldest idle ones are closed first.
CLAUDE_IDLE_MAX = int(os.environ.get("HOME_AGENT_CLAUDE_IDLE_MAX", "4"))
MAX_COMMAND_OUTPUT_CHARS = int(os.environ.get("HOME_AGENT_MAX_COMMAND_OUTPUT_CHARS", "1800"))


# Commands and tool output shown inline are not markdown. A ``` line inside
# them (a heredoc, or output cut off mid code block) would open a fence the
# phone app never sees closed, turning the rest of the reply into raw text.
_FENCE_LINE = re.compile(r"(?m)^([ \t]*)```")


def defuse_fences(text: str) -> str:
    return _FENCE_LINE.sub(r"\1'''", text)
SHOW_SUCCESSFUL_COMMAND_OUTPUT = os.environ.get("HOME_AGENT_SHOW_COMMAND_OUTPUT", "0") == "1"
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class StartRequest(BaseModel):
    prompt: str = Field(min_length=1)
    cwd: str = str(DEFAULT_HOME_CONFIG)
    title: Optional[str] = None
    resume_from: Optional[str] = None
    codex_thread_id: Optional[str] = None
    agent: Optional[str] = None
    reasoning_effort: Optional[str] = None
    codex_account: Optional[str] = None
    codex_model: Optional[str] = None
    # Resume as a fork (new session/thread id) because another live process,
    # e.g. a tmux pane or an SSH terminal, still owns the original session.
    fork_session: bool = False


class ExternalSession(BaseModel):
    """An agent session on this machine that Home Agent did not start."""

    agent: str
    thread_id: str
    title: str
    cwd: str
    updated_at: float
    context_tokens: Optional[int] = None
    model: Optional[str] = None
    live: bool = False
    live_detail: Optional[str] = None


class AdoptRequest(BaseModel):
    agent: str
    thread_id: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9-]+$")


class ResumeRequest(BaseModel):
    prompt: str = Field(min_length=1)
    title: Optional[str] = None
    agent: Optional[str] = None
    reasoning_effort: Optional[str] = None
    codex_account: Optional[str] = None
    codex_model: Optional[str] = None


class CodexAccountInfo(BaseModel):
    account_id: str
    label: str
    codex_home: str
    is_default: bool = False
    authenticated: bool = False


class CodexAccountLabelRequest(BaseModel):
    label: str = Field(min_length=1, max_length=80)


class CodexLoginSessionInfo(BaseModel):
    login_session_id: str
    account_id: str
    status: str
    verification_uri: Optional[str] = None
    user_code: Optional[str] = None
    output: str = ""
    returncode: Optional[int] = None
    error: Optional[str] = None


class CodexModelInfo(BaseModel):
    model_id: str
    label: str
    description: str = ""
    is_default: bool = False
    deprecated: bool = False
    replacement: Optional[str] = None


class SessionInfo(BaseModel):
    session_id: str
    status: str
    cwd: str
    log_path: str
    started_at: float
    returncode: Optional[int] = None
    title: Optional[str] = None
    display_title: Optional[str] = None
    latest_title: Optional[str] = None
    preview: Optional[str] = None
    root_session_id: Optional[str] = None
    agent: Optional[str] = "codex"
    reasoning_effort: Optional[str] = None
    codex_account: Optional[str] = None
    codex_model: Optional[str] = None
    codex_thread_id: Optional[str] = None
    resume_from: Optional[str] = None
    # Completed Claude turns on this process; the gateway keys its "finished"
    # push on it because one kept-alive session now serves many turns.
    turn: int = 0
    # Size of the last model request vs. the model's window (the context meter).
    context_tokens: Optional[int] = None
    context_window: Optional[int] = None


class SessionLog(BaseModel):
    session_id: str
    text: str
    truncated: bool = False


class CodexSession:
    def __init__(self, session_id: str, request: StartRequest):
        self.session_id = session_id
        self.cwd = Path(request.cwd).resolve()
        self.title = request.title or "Voice Codex session"
        self.resume_from = request.resume_from
        self.codex_thread_id = request.codex_thread_id
        self.fork_session = bool(request.fork_session)
        self.agent = normalize_agent(request.agent)
        self.reasoning_effort = normalize_reasoning_effort(request.reasoning_effort)
        self.codex_account = normalize_codex_account(request.codex_account)
        self.codex_home = codex_home_for_account(self.codex_account)
        if self.agent == "claude":
            self.codex_model = normalize_codex_model(request.codex_model) or default_claude_model()
        else:
            self.codex_model = resolve_codex_model(request.codex_model, self.codex_home)
        self.started_at = time.time()
        self.returncode: Optional[int] = None
        self.status = "starting"
        self.subscribers: set[asyncio.Queue[dict]] = set()
        self.loop = asyncio.get_running_loop()
        self.proc: Optional[subprocess.Popen] = None
        self.master_fd: Optional[int] = None
        self.use_pty = CODEX_MODE == "interactive"
        self.auth_required_sent = False
        # Claude bidirectional-session state. The CLI runs with
        # --input-format stream-json and stays alive until stdin closes, so
        # background work it parked on (run_in_background Bash, Monitor,
        # subagents, ScheduleWakeup) survives the end of a turn and the harness
        # wakes the model itself. We decide "done" from the task list, not exit.
        self.render_state = ClaudeRenderState()
        self.stdin_closed = False
        self.wait_token = 0
        self.turn = 0
        self.context_tokens: Optional[int] = None
        self.context_window: Optional[int] = None
        self.idle_token = 0
        self.idle_since: Optional[float] = None
        self.waiting_since: Optional[float] = None
        self.session_dir = DEFAULT_SESSION_ROOT / time.strftime("%Y-%m-%d") / session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)
        remember_session_dir(session_id, self.session_dir)
        self.log_path = self.session_dir / "codex.log"
        self.prompt_path = self.session_dir / "prompt.txt"
        self.meta_path = self.session_dir / "metadata.json"
        self.prompt_path.write_text(request.prompt, encoding="utf-8")

    def command(self, prompt: str) -> list[str]:
        if self.agent == "claude":
            return self.claude_command(prompt)
        if CODEX_MODE == "exec":
            if self.codex_thread_id and self.fork_session:
                # `exec fork` runs in the process cwd and takes no --all.
                cmd = [CODEX_BIN, "exec", "fork", "--json", "--skip-git-repo-check"]
            elif self.codex_thread_id:
                cmd = [
                    CODEX_BIN,
                    "exec",
                    "resume",
                    "--json",
                    "--all",
                    "--skip-git-repo-check",
                ]
            else:
                cmd = [
                    CODEX_BIN,
                    "exec",
                    "--json",
                    "--color",
                    "never",
                    "-C",
                    str(self.cwd),
                    "--skip-git-repo-check",
                ]
        else:
            cmd = [CODEX_BIN, "--no-alt-screen", "-C", str(self.cwd)]
        if CODEX_DANGER_BYPASS:
            cmd.append("--dangerously-bypass-approvals-and-sandbox")
        else:
            cmd.extend(["-s", CODEX_SANDBOX])
            if CODEX_MODE != "exec":
                cmd.extend(["-a", CODEX_APPROVALS])
        if self.codex_model:
            cmd.extend(["-m", self.codex_model])
        if self.reasoning_effort:
            cmd.extend(["-c", f'model_reasoning_effort="{self.reasoning_effort}"'])
        if CODEX_MODE == "exec" and self.codex_thread_id:
            cmd.append(self.codex_thread_id)
        cmd.append(prompt)
        return cmd

    def claude_command(self, prompt: str) -> list[str]:
        # The prompt is NOT passed on argv: it is written to stdin as a
        # stream-json user message so the session stays open afterwards.
        cmd = [
            CLAUDE_BIN,
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
        ]
        if CODEX_DANGER_BYPASS:
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.extend(["--permission-mode", "acceptEdits"])
        if self.codex_thread_id:
            cmd.extend(["--resume", self.codex_thread_id])
            if self.fork_session:
                cmd.append("--fork-session")
        if self.codex_model:
            cmd.extend(["--model", self.codex_model])
        if self.reasoning_effort:
            cmd.extend(["--effort", self.reasoning_effort])
        return cmd

    async def start(self, prompt: str) -> None:
        if not self.cwd.exists():
            raise HTTPException(status_code=400, detail=f"cwd does not exist: {self.cwd}")

        cmd = self.command(prompt)
        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        env.setdefault("NO_COLOR", "1")
        if self.agent == "claude" or uses_machine_codex_home(self.codex_account):
            env.pop("CODEX_HOME", None)
        else:
            self.codex_home.mkdir(parents=True, exist_ok=True)
            env["CODEX_HOME"] = str(self.codex_home)

        metadata = {
            "session_id": self.session_id,
            "agent": self.agent,
            "title": self.title,
            "cwd": str(self.cwd),
            "started_at": self.started_at,
            # Claude's prompt goes over stdin, so its argv has nothing to redact.
            "command": cmd if self.agent == "claude" else redact_prompt(cmd),
            "danger_bypass": CODEX_DANGER_BYPASS,
            "sandbox": CODEX_SANDBOX,
            "approvals": CODEX_APPROVALS,
            "mode": CODEX_MODE,
            "reasoning_effort": self.reasoning_effort,
            "codex_account": self.codex_account,
            "codex_model": self.codex_model,
            "codex_home": str(self.codex_home),
            "codex_thread_id": self.codex_thread_id,
            "resume_from": self.resume_from,
        }
        self.meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

        if self.use_pty:
            master_fd, slave_fd = pty.openpty()
            self.master_fd = master_fd
            self.proc = subprocess.Popen(
                cmd,
                cwd=str(self.cwd),
                env=env,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                preexec_fn=os.setsid,
            )
            os.close(slave_fd)
            read_target = self._read_pty_loop
        else:
            self.proc = subprocess.Popen(
                cmd,
                cwd=str(self.cwd),
                env=env,
                stdin=subprocess.PIPE if self.agent == "claude" else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                close_fds=True,
                preexec_fn=os.setsid,
            )
            read_target = self._read_exec_loop
            if self.agent == "claude":
                self.write_user_message(prompt)

        self.status = "running"
        threading.Thread(target=read_target, name=f"reader-{self.session_id}", daemon=True).start()
        threading.Thread(target=self._wait_loop, name=f"wait-{self.session_id}", daemon=True).start()
        await self.broadcast({"type": "status", "status": self.status, "session_id": self.session_id})

    def _read_pty_loop(self) -> None:
        assert self.master_fd is not None
        with self.log_path.open("ab") as log:
            while True:
                try:
                    ready, _, _ = select.select([self.master_fd], [], [], 0.2)
                    if not ready:
                        if self.proc and self.proc.poll() is not None:
                            break
                        continue
                    data = os.read(self.master_fd, 4096)
                    if not data:
                        break
                    log.write(data)
                    log.flush()
                    text = data.decode("utf-8", errors="replace")
                    self.maybe_broadcast_auth_required(text)
                    self.loop.call_soon_threadsafe(
                        asyncio.create_task,
                        self.broadcast({"type": "output", "data": text}),
                    )
                except OSError:
                    break

    def _read_exec_loop(self) -> None:
        assert self.proc is not None
        assert self.proc.stdout is not None
        with self.log_path.open("a", encoding="utf-8") as log:
            for line in self.proc.stdout:
                log.write(line)
                log.flush()
                self.record_exec_metadata(line)
                self.maybe_broadcast_auth_required(line)
                if self.agent == "claude":
                    text = self.handle_claude_line(line)
                else:
                    text = format_exec_event(line)
                if not text:
                    continue
                self.loop.call_soon_threadsafe(
                    asyncio.create_task,
                    self.broadcast({"type": "output", "data": text}),
                )

    def record_exec_metadata(self, line: str) -> None:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        thread_id = extract_thread_id(event)
        if thread_id:
            self.codex_thread_id = thread_id
            self.update_metadata({"codex_thread_id": thread_id})
        self.record_context_usage(event)

    def record_context_usage(self, event: dict) -> None:
        """Track how full the model's context is (last request size / window)."""
        event_type = event.get("type")
        tokens, window, persist = self.context_tokens, self.context_window, False
        if self.agent == "claude":
            if event_type == "assistant" and not event.get("parent_tool_use_id"):
                # Main-thread request only; subagents have their own context.
                message = event.get("message") or {}
                usage = message.get("usage") or {}
                tokens = (
                    int(usage.get("input_tokens") or 0)
                    + int(usage.get("cache_read_input_tokens") or 0)
                    + int(usage.get("cache_creation_input_tokens") or 0)
                )
                self.claude_model_seen = str(message.get("model") or "")
                if window is None:
                    window = 1_000_000 if "[1m]" in (self.codex_model or "") else 200_000
            elif event_type == "system" and event.get("subtype") == "compact_boundary":
                # No model reply follows a compaction, so the last assistant
                # usage still describes the context that was just dropped.
                post = (event.get("compact_metadata") or {}).get("post_tokens")
                if post is not None:
                    tokens, persist = int(post), True
            elif event_type == "result":
                model_usage = event.get("modelUsage") or {}
                entry = model_usage.get(getattr(self, "claude_model_seen", "")) or {}
                windows = [int(entry.get("contextWindow") or 0)] if entry else [
                    int(v.get("contextWindow") or 0) for v in model_usage.values() if isinstance(v, dict)
                ]
                if windows and max(windows) > 0:
                    window = max(windows)
                persist = True
        elif event_type == "turn.completed":
            # `turn.completed.usage` is a running thread total, not the context
            # size; the rollout's last token_count has the real last request.
            found = codex_context_from_rollout(self.codex_home, self.codex_account, self.codex_thread_id)
            if found:
                tokens, window = found
            persist = True
        if (tokens, window) != (self.context_tokens, self.context_window):
            self.context_tokens, self.context_window = tokens, window
            self.loop.call_soon_threadsafe(
                asyncio.create_task,
                self.broadcast({"type": "context", "tokens": tokens, "window": window}),
            )
        if persist and self.context_tokens is not None:
            self.update_metadata({"context_tokens": self.context_tokens, "context_window": self.context_window})

    # ---- Claude bidirectional session handling -------------------------------

    def write_user_message(self, text: str) -> None:
        """Queue a user turn on the live Claude session's stdin."""
        if not self.proc or self.proc.stdin is None or self.stdin_closed:
            raise HTTPException(status_code=409, detail="claude session is not accepting input")
        payload = {"type": "user", "message": {"role": "user", "content": text}}
        try:
            self.proc.stdin.write(json.dumps(payload) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.stdin_closed = True
            raise HTTPException(status_code=409, detail=f"claude session stdin is closed: {exc}") from exc
        if self.status == "idle":
            # Set before returning so the gateway sees a live status and
            # re-arms its push monitor for this turn.
            self.idle_since = None
            self._set_status("running")
        # Runner-authored marker so log replays show the follow-up turn; the
        # CLI only echoes tool_result user messages, not the ones we send.
        self.render_state.user_turn_pending = self.render_state.wake_count > 0
        marker = {"type": "runner", "subtype": "user_input", "text": text}
        try:
            with self.log_path.open("a", encoding="utf-8") as log:
                log.write(json.dumps(marker) + "\n")
        except OSError:
            pass

    def close_stdin(self) -> None:
        """End the Claude session: EOF on stdin makes the CLI wind down and exit."""
        if self.stdin_closed:
            return
        self.stdin_closed = True
        if self.proc and self.proc.stdin is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass

    def accepts_follow_up(self) -> bool:
        return (
            self.agent == "claude"
            and self.proc is not None
            and self.proc.poll() is None
            and not self.stdin_closed
            and self.status in {"running", "waiting", "idle"}
        )

    def _enter_idle(self) -> None:
        self.idle_token += 1
        self.idle_since = time.time()
        self._set_status("idle", turn=self.turn)
        token = self.idle_token

        def arm() -> None:
            self.loop.call_later(CLAUDE_IDLE_KEEPALIVE_S, self._idle_cap_fired, token)
            trim_idle_sessions()

        self.loop.call_soon_threadsafe(arm)

    def _idle_cap_fired(self, token: int) -> None:
        if self.status == "idle" and self.idle_token == token:
            self.close_stdin()

    def _set_status(self, status: str, **extra: object) -> None:
        self.status = status
        event = {"type": "status", "status": status, "session_id": self.session_id}
        event.update(extra)
        self.loop.call_soon_threadsafe(asyncio.create_task, self.broadcast(event))

    def _schedule_wait_cap(self, token: int) -> None:
        def arm() -> None:
            self.loop.call_later(CLAUDE_WAIT_MAX_S, self._wait_cap_fired, token)

        self.loop.call_soon_threadsafe(arm)

    def _wait_cap_fired(self, token: int) -> None:
        if self.status != "waiting" or self.wait_token != token:
            return
        pending = ", ".join(self.render_state.pending_tasks.values()) or "unknown"
        asyncio.create_task(
            self.broadcast(
                {
                    "type": "output",
                    "data": (
                        f"\n[claude] still waiting on background work after {CLAUDE_WAIT_MAX_S}s "
                        f"({pending}); ending session.\n"
                    ),
                }
            )
        )
        self.close_stdin()

    def handle_claude_line(self, line: str) -> str:
        """Drive session lifecycle from the stream-json events and render output."""
        event = parse_json_line(line)
        if event is None:
            return "" if line.startswith("Reading additional input from stdin") else line
        state = self.render_state
        text = render_claude_event(event, state)
        event_type = event.get("type")
        subtype = event.get("subtype")

        if (
            event_type == "system"
            and subtype == "init"
            and state.wake_count > 0
            and self.status in {"waiting", "idle"}
        ):
            # A wake: the harness started a new turn on its own.
            self.waiting_since = None
            self.idle_since = None
            self._set_status("running")
        elif event_type == "result":
            if not state.pending_tasks:
                self.turn += 1
            if event.get("is_error") or (not state.pending_tasks and CLAUDE_IDLE_KEEPALIVE_S <= 0):
                # Nothing in flight and no keep-alive: the conversation is over.
                self.close_stdin()
            elif not state.pending_tasks:
                # Turn finished. Keep the process warm for a follow-up.
                self._enter_idle()
            else:
                # Idle but the model parked on background work. Keep the session
                # alive; the CLI starts the next turn when the work completes.
                self.wait_token += 1
                self.waiting_since = time.time()
                self._set_status("waiting", tasks=list(state.pending_tasks.values()))
                self._schedule_wait_cap(self.wait_token)
        elif event_type in {"assistant", "user", "runner"} and self.status in {"waiting", "idle"}:
            self.waiting_since = None
            self.idle_since = None
            self._set_status("running")
        return text

    def maybe_broadcast_auth_required(self, line: str) -> None:
        if self.agent != "codex":
            return
        if self.auth_required_sent or not is_auth_required_text(line):
            return
        self.auth_required_sent = True
        self.loop.call_soon_threadsafe(
            asyncio.create_task,
            self.broadcast(
                {
                    "type": "auth_required",
                    "account_id": self.codex_account,
                    "data": (
                        f"\n[codex auth] Login needed for Codex account "
                        f"{self.codex_account}. Open Settings and run Re-auth.\n"
                    ),
                }
            ),
        )

    def _wait_loop(self) -> None:
        assert self.proc is not None
        self.returncode = self.proc.wait()
        self.status = "exited"
        self.loop.call_soon_threadsafe(
            asyncio.create_task,
            self.broadcast(
                {"type": "status", "status": self.status, "returncode": self.returncode}
            ),
        )
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass

    async def broadcast(self, event: dict) -> None:
        stale: list[asyncio.Queue[dict]] = []
        for queue in self.subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                stale.append(queue)
        for queue in stale:
            self.subscribers.discard(queue)

    def update_metadata(self, updates: dict) -> None:
        try:
            metadata = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            metadata = {}
        metadata.update(updates)
        self.meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    async def send_input(self, text: str) -> None:
        if self.accepts_follow_up():
            self.write_user_message(text.rstrip("\n"))
            await self.broadcast({"type": "output", "data": "\n[input queued for claude]\n"})
            return
        if self.status != "running":
            raise HTTPException(status_code=409, detail="session is not running")
        if not self.use_pty:
            await self.broadcast(
                {
                    "type": "output",
                    "data": "\n[input queued for future sessions; this run cannot receive live steering]\n",
                }
            )
            return
        if self.master_fd is None:
            raise HTTPException(status_code=409, detail="session is not running")
        os.write(self.master_fd, text.encode("utf-8"))

    async def stop(self) -> None:
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
        except ProcessLookupError:
            return
        await asyncio.sleep(2)
        if self.proc.poll() is None:
            os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)

    def info(self) -> SessionInfo:
        root_id, display_title, preview = session_display_context(
            self.session_id,
            {
                "session_id": self.session_id,
                "title": self.title,
                "resume_from": self.resume_from,
                "reasoning_effort": self.reasoning_effort,
                "codex_account": self.codex_account,
                "codex_model": self.codex_model,
            },
        )
        return SessionInfo(
            session_id=self.session_id,
            status=self.status,
            cwd=str(self.cwd),
            log_path=str(self.log_path),
            started_at=self.started_at,
            returncode=self.returncode,
            title=self.title,
            display_title=display_title,
            latest_title=self.title,
            preview=preview,
            root_session_id=root_id,
            agent=self.agent,
            reasoning_effort=self.reasoning_effort,
            codex_account=self.codex_account,
            codex_model=self.codex_model,
            codex_thread_id=self.codex_thread_id,
            resume_from=self.resume_from,
            turn=self.turn,
            context_tokens=self.context_tokens,
            context_window=self.context_window,
        )


class CodexLoginSession:
    def __init__(self, login_session_id: str, account_id: str):
        self.login_session_id = login_session_id
        self.account_id = normalize_codex_account(account_id)
        self.codex_home = codex_home_for_account(self.account_id)
        self.status = "starting"
        self.output = ""
        self.returncode: Optional[int] = None
        self.error: Optional[str] = None
        self.proc: Optional[subprocess.Popen] = None
        self.lock = threading.Lock()

    def start(self) -> None:
        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        env.setdefault("NO_COLOR", "1")
        if uses_machine_codex_home(self.account_id):
            env.pop("CODEX_HOME", None)
        else:
            self.codex_home.mkdir(parents=True, exist_ok=True)
            env["CODEX_HOME"] = str(self.codex_home)

        try:
            self.proc = subprocess.Popen(
                [CODEX_BIN, "login", "--device-auth"],
                cwd=str(DEFAULT_HOME_CONFIG),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                close_fds=True,
                preexec_fn=os.setsid,
            )
        except OSError as exc:
            self.status = "failed"
            self.error = str(exc)
            return

        self.status = "running"
        threading.Thread(target=self._read_loop, name=f"codex-login-{self.login_session_id}", daemon=True).start()
        threading.Thread(target=self._wait_loop, name=f"codex-login-wait-{self.login_session_id}", daemon=True).start()

    def _read_loop(self) -> None:
        assert self.proc is not None
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = strip_ansi(line)
            with self.lock:
                self.output += line
                if len(self.output) > 12000:
                    self.output = self.output[-12000:]

    def _wait_loop(self) -> None:
        assert self.proc is not None
        self.returncode = self.proc.wait()
        with self.lock:
            if self.status == "cancelled":
                return
            self.status = "complete" if self.returncode == 0 else "failed"
            if self.returncode != 0 and not self.error:
                self.error = f"codex login exited with {self.returncode}"

    def cancel(self) -> None:
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
        with self.lock:
            self.status = "cancelled"

    def info(self) -> CodexLoginSessionInfo:
        with self.lock:
            output = self.output
            status = self.status
            error = self.error
        verification_uri, user_code = parse_device_auth_output(output)
        return CodexLoginSessionInfo(
            login_session_id=self.login_session_id,
            account_id=self.account_id,
            status=status,
            verification_uri=verification_uri,
            user_code=user_code,
            output=output,
            returncode=self.returncode,
            error=error,
        )


def redact_prompt(cmd: list[str]) -> list[str]:
    if not cmd:
        return cmd
    return [*cmd[:-1], "<prompt>"]


def normalize_agent(value: object) -> str:
    agent = str(value or "codex").strip().lower()
    if agent not in ALLOWED_AGENTS:
        raise HTTPException(status_code=400, detail=f"invalid agent: {value}")
    return agent


def configured_claude_models() -> list[CodexModelInfo]:
    models: list[CodexModelInfo] = []
    seen: set[str] = set()
    for entry in CLAUDE_MODELS.split(","):
        raw = entry.strip()
        if not raw:
            continue
        model_id, _, label = raw.partition(":")
        normalized = normalize_codex_model(model_id)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        models.append(
            CodexModelInfo(
                model_id=normalized,
                label=label.strip() or normalized,
                is_default=not models,
            )
        )
    return models


_claude_models_cache: tuple[float, list[CodexModelInfo]] = (0.0, [])
# picker value -> resolved model name, from the same CLI answer
_claude_resolved_models: dict[str, str] = {}
CLAUDE_MODELS_CACHE_S = 600


def claude_models_from_cli() -> list[CodexModelInfo]:
    """Ask the installed CLI what it offers, the way the Agent SDK does: an
    `initialize` control request on the stream-json pipe. No model call."""
    proc = subprocess.Popen(
        [CLAUDE_BIN, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        cwd=str(DEFAULT_HOME_CONFIG),
    )
    request = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}
    try:
        out, _ = proc.communicate(json.dumps(request) + "\n", timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        return []
    raw_models: list[dict] = []
    for line in out.splitlines():
        event = parse_json_line(line)
        if not event or event.get("type") != "control_response":
            continue
        response = event.get("response") or {}
        body = response.get("response") if isinstance(response.get("response"), dict) else response
        raw_models = [m for m in (body.get("models") or []) if isinstance(m, dict)]
        break
    default_resolved = next((m.get("resolvedModel") for m in raw_models if m.get("value") == "default"), None)
    models: list[CodexModelInfo] = []
    for entry in raw_models:
        value = str(entry.get("value") or "")
        if not value or value == "default":
            continue
        if entry.get("resolvedModel"):
            _claude_resolved_models[value] = str(entry["resolvedModel"])
        # Older CLIs put the name in the description ("Opus 5 · Best for
        # everyday, complex tasks"); since 2.1.28x it is in displayName and
        # the description is only a tagline, often shared by several models.
        description = str(entry.get("description") or "")
        headline, separator, rest = description.partition(" \u00b7 ")
        if not separator:
            headline, rest = "", description
        display_name = str(entry.get("displayName") or "")
        models.append(
            CodexModelInfo(
                model_id=value,
                label=display_name or headline or value,
                description=rest,
                is_default=bool(default_resolved) and entry.get("resolvedModel") == default_resolved
                and not any(m.is_default for m in models),
            )
        )
    preferred = next(
        (m for m in models
         if CLAUDE_PREFERRED_DEFAULT
         and _claude_resolved_models.get(m.model_id, "").split("[")[0] == CLAUDE_PREFERRED_DEFAULT),
        None,
    )
    if preferred:
        for m in models:
            m.is_default = m is preferred
    return models


def claude_picker_model(transcript_model: Optional[str]) -> Optional[str]:
    """Picker id for the model name a transcript records ("claude-fable-5-1"
    -> "claude-fable-5-1[1m]"), so an adopted session resumes on its own model."""
    name = (transcript_model or "").split("[")[0].strip()
    if not name or name.startswith("<"):
        return None
    for value, resolved in _claude_resolved_models.items():
        if resolved.split("[")[0] == name:
            return value
    return normalize_codex_model(name)


def discover_claude_models(force: bool = False) -> list[CodexModelInfo]:
    """CLI-reported models (cached), falling back to HOME_AGENT_CLAUDE_MODELS."""
    global _claude_models_cache
    cached_at, cached = _claude_models_cache
    if cached and not force and time.time() - cached_at < CLAUDE_MODELS_CACHE_S:
        return cached
    try:
        models = claude_models_from_cli()
    except OSError:
        models = []
    if models:
        _claude_models_cache = (time.time(), models)
        return models
    return cached or configured_claude_models()


def default_claude_model() -> Optional[str]:
    # Never blocks: uses whatever discovery has cached, else the env list.
    models = _claude_models_cache[1] or configured_claude_models()
    return next((m.model_id for m in models if m.is_default), models[0].model_id if models else None)


def codex_context_from_rollout(
    codex_home: Path, account_id: str, thread_id: Optional[str]
) -> Optional[tuple[int, Optional[int]]]:
    """(last request input tokens, context window) from the thread's rollout."""
    if not thread_id:
        return None
    home = default_machine_codex_home() if uses_machine_codex_home(account_id) else codex_home
    rollouts = sorted((home / "sessions").glob(f"*/*/*/rollout-*{thread_id}.jsonl"))
    if not rollouts:
        return None
    try:
        with rollouts[-1].open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(handle.tell() - 400_000, 0))
            tail = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        if '"token_count"' not in line:
            continue
        event = parse_json_line(line)
        info = ((event or {}).get("payload") or {}).get("info") or {}
        last = info.get("last_token_usage") or {}
        if last.get("input_tokens"):
            window = info.get("model_context_window")
            return int(last["input_tokens"]), int(window) if window else None
    return None


def extract_thread_id(event: dict) -> Optional[str]:
    if event.get("type") == "thread.started":
        thread_id = event.get("thread_id")
    elif event.get("type") == "system" and event.get("subtype") == "init":
        thread_id = event.get("session_id")
    else:
        return None
    return thread_id if isinstance(thread_id, str) and thread_id else None


def normalize_reasoning_effort(value: Optional[str]) -> str:
    effort = (value or CODEX_REASONING_EFFORT or "medium").strip().lower()
    if effort == "extra_high":
        effort = "xhigh"
    if effort not in ALLOWED_REASONING_EFFORTS:
        raise HTTPException(status_code=400, detail=f"invalid reasoning_effort: {value}")
    return effort


def normalize_codex_model(value: object) -> Optional[str]:
    raw = value
    model = str(raw or "").strip()
    if not model:
        return None
    if not re.fullmatch(r"[A-Za-z0-9._:/+\[\]-]+", model):
        raise HTTPException(status_code=400, detail=f"invalid codex_model: {value}")
    return model


def resolve_codex_model(value: object, codex_home: Path) -> Optional[str]:
    requested = normalize_codex_model(value)
    if requested:
        return requested
    if CODEX_MODEL:
        return normalize_codex_model(CODEX_MODEL)
    return read_codex_config_model(codex_home) or default_codex_model_from_config_only()


def default_codex_model() -> Optional[str]:
    current = default_codex_model_from_config_only()
    if current:
        return current
    models = discover_codex_models()
    first = next((model for model in models if model.is_default), None) or (models[0] if models else None)
    return first.model_id if first else None


def read_codex_config_model(codex_home: Path) -> Optional[str]:
    config_path = codex_home / "config.toml"
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'(?m)^\s*model\s*=\s*["\']([^"\']+)["\']\s*$', text)
    return normalize_codex_model(match.group(1)) if match else None


def discover_codex_models() -> list[CodexModelInfo]:
    for source in (codex_models_from_cli, codex_models_from_cache):
        models = source()
        if models:
            return mark_default_codex_model(models)
    fallback = default_codex_model()
    if fallback:
        return [CodexModelInfo(model_id=fallback, label=fallback, is_default=True)]
    return []


def codex_models_from_cli() -> list[CodexModelInfo]:
    try:
        proc = subprocess.run(
            [CODEX_BIN, "debug", "models"],
            cwd=str(DEFAULT_HOME_CONFIG),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    return parse_codex_model_catalog(payload)


def codex_models_from_cache() -> list[CodexModelInfo]:
    cache_path = default_machine_codex_home() / "models_cache.json"
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return parse_codex_model_catalog(payload)


def parse_codex_model_catalog(payload: object) -> list[CodexModelInfo]:
    if not isinstance(payload, dict):
        return []
    raw_models = payload.get("models")
    if not isinstance(raw_models, list):
        return []
    models: list[CodexModelInfo] = []
    seen: set[str] = set()
    migrations = codex_model_migrations(default_machine_codex_home())
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        visibility = str(item.get("visibility") or "")
        if visibility and visibility != "list":
            continue
        model_id = normalize_codex_model(item.get("slug"))
        if not model_id or model_id in seen:
            continue
        upgrade = item.get("upgrade") if isinstance(item.get("upgrade"), dict) else {}
        replacement = migrations.get(model_id)
        if not replacement and upgrade:
            replacement = normalize_codex_model(upgrade.get("model") or upgrade.get("replacement"))
        status = str(item.get("status") or "").lower()
        seen.add(model_id)
        models.append(
            CodexModelInfo(
                model_id=model_id,
                label=str(item.get("display_name") or model_id),
                description=str(item.get("description") or ""),
                deprecated=model_id in migrations or bool(item.get("deprecated")) or status == "deprecated",
                replacement=replacement,
            )
        )
    models.sort(key=lambda model: model.model_id, reverse=True)
    return models


def mark_default_codex_model(models: list[CodexModelInfo]) -> list[CodexModelInfo]:
    current = default_codex_model_from_config_only()
    if not current and models:
        current = models[0].model_id
    for model in models:
        model.is_default = model.model_id == current
    return models


def default_codex_model_from_config_only() -> Optional[str]:
    if CODEX_MODEL:
        return normalize_codex_model(CODEX_MODEL)
    return read_codex_config_model(default_machine_codex_home())


def codex_model_migrations(codex_home: Path) -> dict[str, str]:
    config_path = codex_home / "config.toml"
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError:
        return {}
    match = re.search(r"(?ms)^\s*\[notice\.model_migrations\]\s*(.*?)(?:^\s*\[|\Z)", text)
    if not match:
        return {}
    migrations: dict[str, str] = {}
    for old_model, new_model in re.findall(r'(?m)^\s*["\']([^"\']+)["\']\s*=\s*["\']([^"\']+)["\']\s*$', match.group(1)):
        old = normalize_codex_model(old_model)
        new = normalize_codex_model(new_model)
        if old and new:
            migrations[old] = new
    return migrations


def configured_codex_accounts() -> list[CodexAccountInfo]:
    accounts: list[CodexAccountInfo] = []
    seen: set[str] = set()
    label_overrides = load_codex_account_labels()
    for entry in CODEX_ACCOUNTS.split(","):
        raw = entry.strip()
        if not raw:
            continue
        account_id, _, label = raw.partition(":")
        account_id = normalize_account_id(account_id)
        if not account_id or account_id in seen:
            continue
        seen.add(account_id)
        account_home = codex_home_for_account(account_id)
        accounts.append(
            CodexAccountInfo(
                account_id=account_id,
                label=label_overrides.get(account_id) or label.strip() or account_id,
                codex_home=str(account_home),
                is_default=account_id == normalize_account_id(CODEX_DEFAULT_ACCOUNT),
                authenticated=(account_home / "auth.json").is_file(),
            )
        )
    if not accounts:
        account_id = "default"
        account_home = codex_home_for_account(account_id)
        accounts.append(
            CodexAccountInfo(
                account_id=account_id,
                label="Default",
                codex_home=str(account_home),
                is_default=True,
                authenticated=(account_home / "auth.json").is_file(),
            )
        )
    if not any(account.is_default for account in accounts):
        accounts[0].is_default = True
    return accounts


def load_codex_account_labels() -> dict[str, str]:
    try:
        data = json.loads(CODEX_ACCOUNT_LABELS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    labels: dict[str, str] = {}
    for raw_account_id, raw_label in data.items():
        account_id = normalize_account_id(raw_account_id)
        label = normalize_account_label(raw_label)
        if account_id and label:
            labels[account_id] = label
    return labels


def save_codex_account_label(account_id: str, label: str) -> CodexAccountInfo:
    normalized_account_id = normalize_codex_account(account_id)
    normalized_label = normalize_account_label(label)
    if not normalized_label:
        raise HTTPException(status_code=400, detail="label is required")
    labels = load_codex_account_labels()
    labels[normalized_account_id] = normalized_label
    CODEX_ACCOUNT_LABELS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CODEX_ACCOUNT_LABELS_PATH.with_suffix(CODEX_ACCOUNT_LABELS_PATH.suffix + ".tmp")
    tmp_path.write_text(json.dumps(labels, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(CODEX_ACCOUNT_LABELS_PATH)
    for account in configured_codex_accounts():
        if account.account_id == normalized_account_id:
            return account
    raise HTTPException(status_code=404, detail="account not found")


def normalize_account_id(value: object) -> str:
    account_id = str(value or "").strip().lower()
    account_id = re.sub(r"[^a-z0-9_-]+", "-", account_id).strip("-")
    return account_id


def normalize_account_label(value: object) -> str:
    label = " ".join(str(value or "").split()).strip()
    return label[:80]


def default_codex_account() -> str:
    for account in configured_codex_accounts():
        if account.is_default:
            return account.account_id
    return configured_codex_accounts()[0].account_id


def normalize_codex_account(value: object) -> str:
    requested = normalize_account_id(value) if value is not None else ""
    account_ids = {account.account_id for account in configured_codex_accounts()}
    if not requested or requested not in account_ids:
        # Retired accounts (old sessions, a stale phone pref) fall back to the
        # default login instead of failing the request.
        requested = default_codex_account()
    return requested


def codex_home_for_account(account_id: str) -> Path:
    safe_id = normalize_account_id(account_id)
    if uses_machine_codex_home(safe_id):
        return default_machine_codex_home()
    if not safe_id:
        safe_id = "default"
    return CODEX_ACCOUNTS_ROOT / safe_id


def uses_machine_codex_home(account_id: str) -> bool:
    return normalize_account_id(account_id) == MACHINE_CODEX_ACCOUNT_ID


def default_machine_codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def codex_thread_writer(codex_home: Path, thread_id: str) -> Optional[str]:
    """pid holding the thread's writer lock, if any. Codex flocks
    thread-writer-locks/<id>.lock for as long as a process (an interactive
    `codex resume` in a terminal, say) owns the thread, and refuses a second
    writer. Read from /proc/locks so we never contend for the lock, and a
    stale file left by a crash does not count."""
    try:
        inode = (codex_home / "thread-writer-locks" / f"{thread_id}.lock").stat().st_ino
        locks = Path("/proc/locks").read_text()
    except OSError:
        return None
    for line in locks.splitlines():
        fields = line.split()
        # "1: FLOCK  ADVISORY  WRITE 3632628 fc:00:6946818 0 EOF"
        if len(fields) >= 6 and fields[1] == "FLOCK" and fields[5].rsplit(":", 1)[-1] == str(inode):
            return fields[4]
    return None


def parse_device_auth_output(output: str) -> tuple[Optional[str], Optional[str]]:
    cleaned = strip_ansi(output)
    uri_match = re.search(r"https?://[^\s)>\]]+", cleaned)
    code_match = re.search(r"\b([A-Z0-9]{4}(?:-[A-Z0-9]{4,6})+)\b", cleaned)
    user_code = code_match.group(1) if code_match else None
    return (uri_match.group(0).rstrip(".,") if uri_match else None, user_code)


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def is_auth_required_text(text: str) -> bool:
    lowered = text.lower()
    auth_markers = (
        "token_invalidated",
        "refresh_token_invalidated",
        "refresh_token_reused",
        "401 unauthorized",
        "please log out and sign in again",
        "please try signing in again",
        "access token could not be refreshed",
    )
    return any(marker in lowered for marker in auth_markers)


class ClaudeRenderState:
    """Per-session context needed to render a Claude stream-json log faithfully.

    Shared by the live reader and the log replay so both show the same thing:
    repeated `init` events (wakes) render as "woke up", task notifications get
    their descriptions, and a `result` with work in flight renders as waiting.
    """

    def __init__(self) -> None:
        self.wake_count = 0
        self.pending_tasks: dict[str, str] = {}
        self.task_descriptions: dict[str, str] = {}
        self.user_turn_pending = False


def parse_json_line(line: str) -> Optional[dict]:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def render_claude_event(event: dict, state: ClaudeRenderState) -> str:
    event_type = event.get("type")
    subtype = event.get("subtype")
    if event_type == "runner":
        if subtype == "user_input":
            # The CLI re-emits `init` for the turn this starts; not a self-wake.
            state.user_turn_pending = True
            text = str(event.get("text") or "").strip()
            return f"\n> {text}\n" if text else ""
        return ""
    if event_type == "system":
        if subtype == "background_tasks_changed":
            tasks = event.get("tasks") or []
            state.pending_tasks = {
                str(t.get("task_id")): str(t.get("description") or t.get("task_type") or "task")
                for t in tasks
                if isinstance(t, dict) and t.get("task_id")
            }
            state.task_descriptions.update(state.pending_tasks)
            return ""
        if subtype == "task_notification":
            task_id = str(event.get("task_id") or "")
            desc = state.task_descriptions.get(task_id, task_id or "task")
            status = str(event.get("status") or "finished")
            return f"\n[claude] background task {status}: {desc}\n"
        if subtype == "status" and event.get("status") == "compacting":
            return "\n[claude] compacting context...\n"
        if subtype == "compact_boundary":
            meta = event.get("compact_metadata") or {}
            pre, post = meta.get("pre_tokens"), meta.get("post_tokens")
            if pre and post is not None:
                return f"[claude] compacted: {int(pre):,} -> {int(post):,} conversation tokens\n"
            return "[claude] compacted\n"
        if subtype == "init":
            state.wake_count += 1
            if state.wake_count > 1:
                if state.user_turn_pending:
                    state.user_turn_pending = False
                    return ""
                return "\n[claude] woke up\n"
            state.user_turn_pending = False
            return format_claude_event(event)
        return ""
    if event_type == "result":
        text = format_claude_event(event)
        if not event.get("is_error") and state.pending_tasks:
            pending = ", ".join(state.pending_tasks.values())
            return f"{text}[claude] waiting on background work: {pending}\n"
        return text
    return format_claude_event(event)


def format_exec_event(line: str, claude_state: Optional[ClaudeRenderState] = None) -> str:
    if line.startswith("Reading additional input from stdin"):
        return ""
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return line
    if not isinstance(event, dict):
        return line

    event_type = event.get("type")
    if event_type in {"system", "assistant", "user", "result", "runner"}:
        if claude_state is not None:
            return render_claude_event(event, claude_state)
        return format_claude_event(event)
    if event_type == "thread.started":
        thread_id = event.get("thread_id")
        if thread_id:
            return f"[codex] session started ({thread_id})\n"
        return "[codex] session started\n"
    if event_type == "turn.started":
        return "[codex] working...\n"
    if event_type == "turn.completed":
        usage = event.get("usage") or {}
        input_tokens = usage.get("input_tokens")
        cached_input_tokens = usage.get("cached_input_tokens")
        output_tokens = usage.get("output_tokens")
        parts = []
        if input_tokens is not None:
            parts.append(f"{input_tokens} input")
        if cached_input_tokens is not None:
            parts.append(f"{cached_input_tokens} cached")
        if output_tokens is not None:
            parts.append(f"{output_tokens} output")
        if not parts:
            return "[codex] done\n"
        return f"[codex] done ({', '.join(parts)} tokens)\n"
    if event_type == "error":
        message = event.get("message") or "unknown error"
        return f"[codex error] {message}\n"
    if event_type == "turn.failed":
        error = event.get("error") or {}
        message = error.get("message") or "turn failed"
        return f"[codex failed] {message}\n"
    if event_type == "item.started":
        item = event.get("item") or {}
        return format_item_started(item)
    if event_type == "item.completed":
        item = event.get("item") or {}
        return format_item_completed(item)
    return ""


def format_claude_event(event: dict) -> str:
    event_type = event.get("type")
    if event_type == "system":
        if event.get("subtype") == "init":
            session_id = event.get("session_id")
            model = event.get("model") or ""
            model_label = f" [{model}]" if model else ""
            if session_id:
                return f"[claude] session started ({session_id}){model_label}\n"
            return "[claude] session started\n"
        return ""
    if event_type == "assistant":
        message = event.get("message") or {}
        parts: list[str] = []
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type in {"text", "thinking"}:
                text = str(block.get("text") or block.get("thinking") or "").strip()
                if text:
                    parts.append(f"\n{text}\n")
            elif block_type == "tool_use":
                parts.append(format_claude_tool_use(block))
        return "".join(parts)
    if event_type == "user":
        message = event.get("message") or {}
        parts = []
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                parts.append(format_claude_tool_result(block))
        return "".join(parts)
    if event_type == "result":
        if event.get("is_error"):
            reason = event.get("result") or event.get("error") or "run failed"
            return f"[claude failed] {reason}\n"
        details: list[str] = []
        duration_ms = event.get("duration_ms")
        if isinstance(duration_ms, (int, float)) and duration_ms > 0:
            details.append(f"{duration_ms / 1000:.0f}s")
        usage = event.get("usage") or {}
        output_tokens = usage.get("output_tokens")
        if output_tokens is not None:
            details.append(f"{output_tokens} output tokens")
        cost = event.get("total_cost_usd")
        if isinstance(cost, (int, float)) and cost > 0:
            details.append(f"${cost:.2f}")
        suffix = f" ({', '.join(details)})" if details else ""
        return f"[claude] done{suffix}\n"
    return ""


def format_claude_tool_use(block: dict) -> str:
    name = str(block.get("name") or "tool")
    tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
    if name == "Bash":
        command = str(tool_input.get("command") or "")
        return f"\n$ {defuse_fences(command)}\n" if command else "\n[claude] running command\n"
    target = ""
    for key in ("file_path", "path", "pattern", "query", "url", "description"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            target = value
            break
    label = f" {target}" if target else ""
    return f"[{name}{label}]\n"


def format_claude_tool_result(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        text = "".join(
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    else:
        text = str(content or "")
    text = text.rstrip()
    if block.get("is_error"):
        snippet = defuse_fences(text[:MAX_COMMAND_OUTPUT_CHARS].rstrip())
        return f"[tool error]\n{snippet}\n" if snippet else "[tool error]\n"
    if not text:
        return ""
    if SHOW_SUCCESSFUL_COMMAND_OUTPUT and len(text) <= MAX_COMMAND_OUTPUT_CHARS:
        return f"{text}\n"
    line_count = len(text.splitlines())
    return f"[tool output hidden: {line_count} lines, {len(text)} chars]\n"


def format_item_started(item: dict) -> str:
    item_type = item.get("type")
    if item_type == "command_execution":
        command = item.get("command") or item.get("cmd") or ""
        return f"\n$ {defuse_fences(command)}\n" if command else "\n[codex] running command\n"
    if item_type == "reasoning":
        return "\n[codex] reasoning\n"
    return ""


def format_item_completed(item: dict) -> str:
    item_type = item.get("type")
    if item_type == "agent_message":
        text = item.get("text") or ""
        return f"\n{text.strip()}\n" if text.strip() else ""
    if item_type == "command_execution":
        command = item.get("command") or item.get("cmd") or ""
        output = item.get("aggregated_output") or item.get("output") or item.get("stdout") or ""
        exit_code = item.get("exit_code")
        text = format_command_result(command, str(output), exit_code)
        return f"{text.rstrip()}\n" if text else ""
    if item_type == "reasoning":
        text = item.get("text") or item.get("summary") or ""
        return f"{text.strip()}\n" if isinstance(text, str) and text.strip() else ""
    return ""


def format_command_result(command: str, output: str, exit_code: Optional[int]) -> str:
    output = output.rstrip()
    if exit_code not in (None, 0):
        chunks = [f"[exit {exit_code}]"]
        if output:
            chunks.append(format_command_output(command, output, force_show=True))
        return "\n".join(chunks)

    read_targets = read_command_targets(command)
    if read_targets:
        return summarize_hidden_output("read", read_targets, output)

    action = command_action(command)
    if not output:
        return f"[{action} completed]"

    if SHOW_SUCCESSFUL_COMMAND_OUTPUT:
        return format_command_output(command, output, force_show=False)

    line_count = len(output.splitlines())
    return f"[{action} output hidden: {line_count} lines, {len(output)} chars]"


def format_command_output(command: str, output: str, force_show: bool = False) -> str:
    output = output.rstrip()
    if not output:
        return ""

    read_targets = read_command_targets(command)
    if read_targets:
        return summarize_hidden_output("read", read_targets, output)

    if not force_show and len(output) <= MAX_COMMAND_OUTPUT_CHARS:
        return defuse_fences(output)

    line_count = len(output.splitlines())
    return f"{defuse_fences(output[:MAX_COMMAND_OUTPUT_CHARS].rstrip())}\n[output truncated: {line_count} lines, {len(output)} chars]"


def summarize_hidden_output(action: str, targets: list[str], output: str) -> str:
    line_count = len(output.splitlines())
    target_label = ", ".join(targets[:3])
    if len(targets) > 3:
        target_label += f", +{len(targets) - 3} more"
    return f"[{action} {target_label}; {line_count} lines hidden]"


def command_action(command: str) -> str:
    lowered = command.lower()
    if re.search(r"(^|[\s;&|\"'])rg\s+", lowered):
        return "search"
    if re.search(r"(^|[\s;&|\"'])jq\s+", lowered):
        return "query"
    if re.search(r"(^|[\s;&|\"'])curl\s+", lowered):
        return "request"
    if re.search(r"(^|[\s;&|\"'])docker\s+logs\s+", lowered):
        return "logs"
    if re.search(r"(^|[\s;&|\"'])ls(\s|$)", lowered):
        return "list"
    return "command"


def read_command_targets(command: str) -> list[str]:
    targets: list[str] = []
    patterns = [
        r"(?:^|[\s;&|\"'])cat\s+((?:[^\s|;&]+(?:\s+|$))+)",
        r"(?:^|[\s;&|\"'])sed\s+-n\s+(?:['\"][^'\"]+['\"]|[^\s]+)\s+([^\s|;&]+)",
        r"(?:^|[\s;&|\"'])head\s+(?:-[^\s]+\s+)?([^\s|;&]+)",
        r"(?:^|[\s;&|\"'])tail\s+(?:-[^\s]+\s+)?([^\s|;&]+)",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, command):
            raw = match.group(1)
            for token in re.split(r"\s+", raw.strip()):
                token = token.strip("'\"")
                if token and not token.startswith("-") and looks_like_file_target(token):
                    targets.append(token)
    return dedupe_preserving_order(targets)


def looks_like_file_target(token: str) -> bool:
    if token in {"/dev/null", "-"}:
        return False
    return bool(re.search(r"[/.\w-]+\.(md|txt|yaml|yml|json|toml|ini|conf|service|py|kt|kts|js|ts|css|html|sh)$", token))


def dedupe_preserving_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


# --- Session index -------------------------------------------------------
# The store holds 1000+ sessions in date folders. Globbing "*/<id>/..." per
# lookup scanned every date folder, and walking a 60-deep resume chain did that
# once per hop, so a 50-row list cost ~2000 scans (4-8 s) and froze the event
# loop. One scandir of the whole store takes ~15 ms, so keep an id -> folder
# map, rescan on a miss (throttled), and cache parsed metadata by mtime.
_SESSION_DIRS: dict[str, Path] = {}
_SESSION_DIRS_AT = 0.0
_SESSION_DIRS_LOCK = threading.Lock()
_SESSION_RESCAN_MIN_S = 2.0
_META_CACHE: dict[Path, tuple[int, dict]] = {}
_THREAD_ID_CACHE: dict[str, str] = {}


def _rescan_session_dirs(force: bool = False) -> None:
    global _SESSION_DIRS, _SESSION_DIRS_AT
    with _SESSION_DIRS_LOCK:
        if not force and time.monotonic() - _SESSION_DIRS_AT < _SESSION_RESCAN_MIN_S:
            return
        found: dict[str, Path] = {}
        try:
            day_dirs = sorted(
                (entry for entry in os.scandir(DEFAULT_SESSION_ROOT) if entry.is_dir()),
                key=lambda entry: entry.name,
            )
        except OSError:
            day_dirs = []
        for day in day_dirs:
            try:
                for entry in os.scandir(day.path):
                    if entry.is_dir() and os.path.exists(os.path.join(entry.path, "metadata.json")):
                        found[entry.name] = Path(entry.path)
            except OSError:
                continue
        _SESSION_DIRS = found
        _SESSION_DIRS_AT = time.monotonic()


def remember_session_dir(session_id: str, directory: Path) -> None:
    _SESSION_DIRS[session_id] = directory


def indexed_session_dir(session_id: str) -> Optional[Path]:
    if not session_id or "/" in session_id:
        return None
    directory = _SESSION_DIRS.get(session_id)
    if directory is not None and (directory / "metadata.json").exists():
        return directory
    _rescan_session_dirs()
    directory = _SESSION_DIRS.get(session_id)
    return directory if directory is not None and (directory / "metadata.json").exists() else None


def all_metadata_paths(newest_first: bool = False) -> list[Path]:
    """Every metadata.json in the store, ordered by date folder then id."""
    _rescan_session_dirs()
    paths = sorted(
        (directory / "metadata.json" for directory in _SESSION_DIRS.values()),
        key=lambda path: (path.parent.parent.name, path.parent.name),
        reverse=newest_first,
    )
    return paths


def load_metadata(path: Path) -> Optional[dict]:
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        _META_CACHE.pop(path, None)
        return None
    cached = _META_CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(metadata, dict):
        return None
    _META_CACHE[path] = (mtime, metadata)
    return metadata


def session_info_from_metadata(path: Path) -> Optional[SessionInfo]:
    metadata = load_metadata(path)
    if metadata is None:
        return None
    session_id = str(metadata.get("session_id") or path.parent.name)
    log_path = str(path.parent / "codex.log")
    title = metadata.get("title")
    agent = str(metadata.get("agent") or "codex")
    root_id, display_title, preview = session_display_context(session_id, metadata)
    return SessionInfo(
        session_id=session_id,
        status="archived",
        cwd=str(metadata.get("cwd") or DEFAULT_HOME_CONFIG),
        log_path=log_path,
        started_at=float(metadata.get("started_at") or path.stat().st_mtime),
        returncode=None,
        title=title,
        display_title=display_title,
        latest_title=title,
        preview=preview,
        root_session_id=root_id,
        agent=agent,
        reasoning_effort=metadata.get("reasoning_effort") or CODEX_REASONING_EFFORT,
        codex_account=metadata.get("codex_account") or default_codex_account(),
        codex_model=metadata.get("codex_model")
        or (default_claude_model() if agent == "claude" else default_codex_model()),
        codex_thread_id=metadata.get("codex_thread_id") or find_codex_thread_id(session_id),
        resume_from=metadata.get("resume_from"),
        context_tokens=metadata.get("context_tokens"),
        context_window=metadata.get("context_window"),
    )


def session_display_context(session_id: str, metadata: dict) -> tuple[str, str, str]:
    chain = session_metadata_chain(session_id, metadata)
    root_metadata = chain[-1][1] if chain else metadata
    root_id = str(root_metadata.get("session_id") or (chain[-1][0] if chain else session_id))
    root_prompt = prompt_request_preview(session_dir_for_id(root_id))
    root_title = root_prompt or clean_session_title(root_metadata.get("title"))

    current_title = clean_session_title(metadata.get("title"))
    display_title = root_title or current_title or session_id
    preview_parts = []
    if root_prompt and root_prompt != display_title:
        preview_parts.append(root_prompt)
    if current_title and not titles_match(current_title, display_title):
        preview_parts.append(f"Latest: {current_title}")
    return root_id, display_title, "  ".join(preview_parts[:2])


def titles_match(first: str, second: str) -> bool:
    return first == second or first.startswith(second[:80]) or second.startswith(first[:80])


def session_metadata_chain(session_id: str, metadata: dict) -> list[tuple[str, dict]]:
    chain: list[tuple[str, dict]] = [(session_id, metadata)]
    seen = {session_id}
    parent_id = metadata.get("resume_from")
    while isinstance(parent_id, str) and parent_id and parent_id not in seen:
        parent_dir = indexed_session_dir(parent_id)
        parent_metadata = load_metadata(parent_dir / "metadata.json") if parent_dir else None
        if parent_metadata is None:
            break
        seen.add(parent_id)
        chain.append((parent_id, parent_metadata))
        parent_id = parent_metadata.get("resume_from")
    return chain


def session_dir_for_id(session_id: str) -> Optional[Path]:
    return indexed_session_dir(session_id)


def clean_session_title(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip()


def prompt_request_preview(session_dir: Optional[Path]) -> str:
    if not session_dir:
        return ""
    prompt_path = session_dir / "prompt.txt"
    try:
        text = prompt_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    marker = "User request transcribed from voice:"
    if marker in text:
        text = text.split(marker, 1)[1]
    return clean_session_title(text)[:240]


def find_session_info(session_id: str) -> Optional[SessionInfo]:
    directory = indexed_session_dir(session_id)
    return session_info_from_metadata(directory / "metadata.json") if directory else None


def find_codex_thread_id(session_id: str) -> Optional[str]:
    cached = _THREAD_ID_CACHE.get(session_id)
    if cached:
        return cached
    directory = indexed_session_dir(session_id)
    log_path = directory / "codex.log" if directory else None
    if not log_path:
        return None
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as log:
            for line in log:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                thread_id = extract_thread_id(event)
                if thread_id:
                    _THREAD_ID_CACHE[session_id] = thread_id
                    return thread_id
    except FileNotFoundError:
        return None
    return None


def find_session_log_path(session_id: str) -> Optional[Path]:
    session = sessions.get(session_id)
    if session:
        return session.log_path
    info = find_session_info(session_id)
    if info:
        return Path(info.log_path)
    return None


def format_session_log(path: Path, max_chars: int) -> tuple[str, bool]:
    if not path.exists():
        return "", False
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", False

    formatted_parts: list[str] = []
    parsed_any = False
    claude_state = ClaudeRenderState()
    for line in raw.splitlines(keepends=True):
        text = format_exec_event(line, claude_state)
        if text:
            formatted_parts.append(text)
            parsed_any = True

    text = "".join(formatted_parts) if parsed_any else raw
    if max_chars > 0 and len(text) > max_chars:
        return "[history truncated]\n" + text[-max_chars:], True
    return text, False


CLAUDE_HOME = Path(os.environ.get("HOME_AGENT_CLAUDE_HOME", str(Path.home() / ".claude")))


def _read_tail(path: Path, max_bytes: int) -> str:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(handle.tell() - max_bytes, 0))
        return handle.read().decode("utf-8", errors="replace")


def _read_head(path: Path, max_bytes: int) -> str:
    with path.open("rb") as handle:
        return handle.read(max_bytes).decode("utf-8", errors="replace")


def live_claude_sessions() -> dict[str, str]:
    """session id -> where it is open, from the CLI's own pid registry."""
    live: dict[str, str] = {}
    for path in (CLAUDE_HOME / "sessions").glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pid, session_id = entry.get("pid"), entry.get("sessionId")
        if not pid or not session_id or not Path(f"/proc/{pid}").exists():
            continue
        if entry.get("kind") != "interactive":
            continue
        pane = str(entry.get("tmux") or "").split(":")[0]
        where = f"tmux {pane}" if pane else f"pid {pid}"
        live[str(session_id)] = f"{where}, {entry.get('status') or 'open'}"
    return live


def known_thread_sessions() -> dict[str, str]:
    """agent thread id -> newest Home Agent session id that uses it."""
    known: dict[str, str] = {}
    for path in all_metadata_paths():
        metadata = load_metadata(path)
        if metadata is None:
            continue
        thread_id = metadata.get("codex_thread_id")
        if thread_id:
            known[str(thread_id)] = str(metadata.get("session_id") or path.parent.name)
    return known


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(block.get("text") or "")
            for block in content
            if isinstance(block, dict) and block.get("type") in {"text", "input_text", "output_text"}
        )
    return ""


def _is_real_prompt(text: str) -> bool:
    stripped = text.lstrip()
    return bool(stripped) and not stripped.startswith(("<", "Caveat:", "# AGENTS.md", "[Request interrupted"))


def describe_claude_transcript(path: Path) -> Optional[ExternalSession]:
    title, last_prompt, cwd, tokens, interactive, model = "", "", "", None, False, None
    try:
        chunks = [_read_tail(path, 300_000)]
        if path.stat().st_size > 300_000:
            chunks.insert(0, _read_head(path, 60_000))
    except OSError:
        return None
    first_prompt = ""
    for chunk in chunks:
        for line in chunk.splitlines():
            event = parse_json_line(line)
            if not event:
                continue
            kind = event.get("type")
            if kind == "ai-title":
                title = str(event.get("aiTitle") or title)
            elif kind == "custom-title":
                title = str(event.get("customTitle") or title)
            elif kind == "last-prompt":
                last_prompt = str(event.get("lastPrompt") or last_prompt)
            if event.get("cwd") and not cwd:
                # First cwd = where it was launched = the project it resumes from
                # (later lines follow the shell's `cd`s).
                cwd = str(event["cwd"])
            if event.get("entrypoint") == "cli":
                interactive = True
            if event.get("isSidechain"):
                continue
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            if kind == "user" and not first_prompt:
                text = _message_text(message.get("content"))
                if _is_real_prompt(text):
                    first_prompt = text
            elif kind == "system" and event.get("subtype") == "compact_boundary":
                # A compaction with no reply after it: the last assistant usage
                # describes the context that was dropped.
                post = (event.get("compactMetadata") or {}).get("postTokens")
                if post is not None:
                    tokens = int(post)
            elif kind == "assistant":
                usage = message.get("usage") or {}
                total = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                tokens = total or tokens
                seen = str(message.get("model") or "")
                if seen and not seen.startswith("<"):  # skip "<synthetic>"
                    model = seen
    if not interactive or not cwd:
        # Headless (`-p`) sessions belong to Home Agent or other automation.
        return None
    label = title or last_prompt or first_prompt
    if not label:
        return None
    return ExternalSession(
        agent="claude",
        thread_id=path.stem,
        title=" ".join(label.split())[:120],
        cwd=cwd,
        updated_at=path.stat().st_mtime,
        context_tokens=tokens,
        model=claude_picker_model(model),
    )


def describe_codex_rollout(path: Path) -> Optional[ExternalSession]:
    try:
        head = _read_head(path, 400_000)
        tail = _read_tail(path, 300_000)
    except OSError:
        return None
    meta = parse_json_line(head.split("\n", 1)[0]) or {}
    payload = meta.get("payload") or {}
    thread_id, cwd = str(payload.get("id") or ""), str(payload.get("cwd") or "")
    if meta.get("type") != "session_meta" or not thread_id or not cwd:
        return None
    if str(payload.get("originator") or "") == "codex_exec":
        return None
    title = ""
    for line in head.splitlines():
        if '"UserMessage"' not in line:
            continue
        item = ((parse_json_line(line) or {}).get("payload") or {}).get("item") or {}
        text = _message_text(item.get("content"))
        if _is_real_prompt(text):
            title = text
            break
    tokens = None
    for line in reversed(tail.splitlines()):
        if '"token_count"' in line:
            info = ((parse_json_line(line) or {}).get("payload") or {}).get("info") or {}
            tokens = (info.get("last_token_usage") or {}).get("input_tokens")
            break
    if not title:
        return None
    return ExternalSession(
        agent="codex",
        thread_id=thread_id,
        title=" ".join(title.split())[:120],
        cwd=cwd,
        updated_at=path.stat().st_mtime,
        context_tokens=int(tokens) if tokens else None,
    )


def find_external_transcript(agent: str, thread_id: str, codex_home: Optional[Path] = None) -> Optional[Path]:
    if agent == "claude":
        return next((CLAUDE_HOME / "projects").glob(f"*/{thread_id}.jsonl"), None)
    home = codex_home or default_machine_codex_home()
    return next((home / "sessions").glob(f"*/*/*/rollout-*{thread_id}.jsonl"), None)


def discover_external_sessions(limit: int) -> list[ExternalSession]:
    known = known_thread_sessions()
    live = live_claude_sessions()
    candidates: list[tuple[str, Path]] = [("claude", p) for p in (CLAUDE_HOME / "projects").glob("*/*.jsonl")]
    candidates += [("codex", p) for p in (default_machine_codex_home() / "sessions").glob("*/*/*/rollout-*.jsonl")]
    candidates.sort(key=lambda item: item[1].stat().st_mtime, reverse=True)
    found: list[ExternalSession] = []
    for agent, path in candidates:
        if len(found) >= limit:
            break
        if agent == "claude" and path.stem in known:
            continue
        session = describe_claude_transcript(path) if agent == "claude" else describe_codex_rollout(path)
        if not session or session.thread_id in known:
            continue
        if agent == "claude" and session.thread_id in live:
            session.live, session.live_detail = True, live[session.thread_id]
        elif agent == "codex":
            writer = codex_thread_writer(default_machine_codex_home(), session.thread_id)
            if writer:
                session.live, session.live_detail = True, f"pid {writer}, open"
        found.append(session)
    return found


def _event_time(event: dict) -> Optional[float]:
    value = event.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def render_external_history(
    agent: str, path: Path, max_chars: int = 120_000, since: Optional[float] = None
) -> tuple[str, str]:
    """(plain-text transcript for the phone's history view, last assistant reply).

    With `since`, only turns written after that epoch time are rendered."""
    parts: list[str] = []
    last_reply = ""
    try:
        raw = _read_tail(path, 3_000_000)
    except OSError:
        return "", ""
    for line in raw.splitlines():
        event = parse_json_line(line)
        if not event:
            continue
        if since is not None and (_event_time(event) or 0.0) <= since:
            continue
        if agent == "claude":
            if event.get("isSidechain") or event.get("type") not in {"user", "assistant"}:
                continue
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            text = _message_text(message.get("content")).strip()
            if not text:
                continue
            if event["type"] == "user":
                if _is_real_prompt(text):
                    parts.append(f"\n> {text}\n")
            else:
                parts.append(f"\n{text}\n")
                last_reply = text
        else:
            payload = event.get("payload") or {}
            if payload.get("type") != "item_completed":
                continue
            item = payload.get("item") or {}
            text = (_message_text(item.get("content")) or str(item.get("text") or "")).strip()
            if item.get("type") == "UserMessage" and _is_real_prompt(text):
                parts.append(f"\n> {text}\n")
            elif item.get("type") == "AgentMessage" and text:
                parts.append(f"\n{text}\n")
                last_reply = text
    history = "".join(parts)
    if len(history) > max_chars:
        history = "[earlier history trimmed]\n" + history[-max_chars:]
    return history, last_reply


def terminal_turns_since(info: "SessionInfo", since: float) -> str:
    """Turns added to this conversation's agent session outside Home Agent
    (e.g. `ha-resume` on a laptop) after `since`, as a block for the phone's
    history view. The runner never sees those turns, so its logs lack them."""
    if not info.codex_thread_id:
        return ""
    agent = normalize_agent(info.agent)
    home = None if agent == "claude" else codex_home_for_account(normalize_codex_account(info.codex_account))
    path = find_external_transcript(agent, info.codex_thread_id, home)
    try:
        if not path or path.stat().st_mtime <= since:
            return ""
    except OSError:
        return ""
    history, _ = render_external_history(agent, path, since=since)
    if not history.strip():
        return ""
    return f"\n[on the computer]\n{history}\n[end of computer turns]\n"


def has_newer_session(info: "SessionInfo") -> bool:
    """Whether a later Home Agent session continues the same agent thread."""
    for path in all_metadata_paths():
        metadata = load_metadata(path)
        if metadata is None:
            continue
        if (
            metadata.get("codex_thread_id") == info.codex_thread_id
            and metadata.get("session_id") != info.session_id
            and float(metadata.get("started_at") or 0) > info.started_at
        ):
            return True
    return False


app = FastAPI(title=APP_NAME)
sessions: dict[str, CodexSession] = {}


def trim_idle_sessions() -> None:
    """Close the oldest idle Claude processes beyond CLAUDE_IDLE_MAX."""
    idle = sorted(
        (s for s in sessions.values() if s.status == "idle" and not s.stdin_closed),
        key=lambda s: s.idle_since or 0.0,
    )
    for session in idle[: max(len(idle) - CLAUDE_IDLE_MAX, 0)]:
        session.close_stdin()
login_sessions: dict[str, CodexLoginSession] = {}


@app.get("/health")
async def health() -> dict:
    return {"ok": True, "service": APP_NAME}


@app.get("/codex/accounts", response_model=list[CodexAccountInfo])
async def list_codex_accounts() -> list[CodexAccountInfo]:
    return configured_codex_accounts()


@app.get("/codex/models", response_model=list[CodexModelInfo])
async def list_codex_models() -> list[CodexModelInfo]:
    return discover_codex_models()


@app.get("/claude/models", response_model=list[CodexModelInfo])
async def list_claude_models(refresh: bool = False) -> list[CodexModelInfo]:
    return await asyncio.to_thread(discover_claude_models, refresh)


@app.on_event("startup")
async def warm_claude_models() -> None:
    asyncio.get_running_loop().run_in_executor(None, discover_claude_models)


@app.post("/codex/accounts/{account_id}/label", response_model=CodexAccountInfo)
async def update_codex_account_label(account_id: str, request: CodexAccountLabelRequest) -> CodexAccountInfo:
    return save_codex_account_label(account_id, request.label)


@app.post("/codex/accounts/{account_id}/login", response_model=CodexLoginSessionInfo)
async def start_codex_account_login(account_id: str) -> CodexLoginSessionInfo:
    normalized_account_id = normalize_codex_account(account_id)
    login_session_id = uuid.uuid4().hex[:12]
    login_session = CodexLoginSession(login_session_id, normalized_account_id)
    login_sessions[login_session_id] = login_session
    login_session.start()
    return login_session.info()


@app.get("/codex/accounts/{account_id}/login/{login_session_id}", response_model=CodexLoginSessionInfo)
async def get_codex_account_login(account_id: str, login_session_id: str) -> CodexLoginSessionInfo:
    normalized_account_id = normalize_codex_account(account_id)
    login_session = login_sessions.get(login_session_id)
    if not login_session or login_session.account_id != normalized_account_id:
        raise HTTPException(status_code=404, detail="unknown login session")
    return login_session.info()


@app.post("/codex/accounts/{account_id}/login/{login_session_id}/cancel", response_model=CodexLoginSessionInfo)
async def cancel_codex_account_login(account_id: str, login_session_id: str) -> CodexLoginSessionInfo:
    normalized_account_id = normalize_codex_account(account_id)
    login_session = login_sessions.get(login_session_id)
    if not login_session or login_session.account_id != normalized_account_id:
        raise HTTPException(status_code=404, detail="unknown login session")
    login_session.cancel()
    return login_session.info()


@app.post("/sessions", response_model=SessionInfo)
async def start_session(request: StartRequest) -> SessionInfo:
    session_id = uuid.uuid4().hex[:12]
    try:
        session = CodexSession(session_id, request)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"session storage is not writable: {exc}",
        ) from exc
    sessions[session_id] = session
    await session.start(request.prompt)
    return session.info()


def list_session_records(limit: int) -> list[SessionInfo]:
    records: list[SessionInfo] = []
    for path in all_metadata_paths(newest_first=True):
        info = session_info_from_metadata(path)
        if info:
            live = sessions.get(info.session_id)
            records.append(live.info() if live else info)
        if len(records) >= limit:
            break
    return records


@app.get("/sessions", response_model=list[SessionInfo])
async def list_sessions(limit: int = 50) -> list[SessionInfo]:
    return await asyncio.to_thread(list_session_records, limit)


@app.get("/sessions/live", response_model=list[SessionInfo])
async def list_live_sessions() -> list[SessionInfo]:
    """Sessions this runner process holds in memory (no disk scan).

    The gateway polls this every minute to find turns to watch for pushes.
    """
    return [session.info() for session in list(sessions.values())]


@app.get("/sessions/{session_id}", response_model=SessionInfo)
async def get_session(session_id: str) -> SessionInfo:
    session = sessions.get(session_id)
    if session:
        return session.info()
    info = find_session_info(session_id)
    if not info:
        raise HTTPException(status_code=404, detail="unknown session")
    return info


@app.get("/sessions/{session_id}/log", response_model=SessionLog)
async def get_session_log(session_id: str, max_chars: int = 200000) -> SessionLog:
    path = find_session_log_path(session_id)
    if not path:
        raise HTTPException(status_code=404, detail="unknown session")
    text, truncated = await asyncio.to_thread(format_session_log, path, max_chars)
    # Turns taken in a terminal since this session last wrote its log (only
    # for the conversation's latest, finished session: a resumed child
    # carries them at the top of its own log instead).
    info = (
        sessions[session_id].info()
        if session_id in sessions
        else await asyncio.to_thread(find_session_info, session_id)
    )
    if info and info.status not in {"starting", "running", "waiting", "idle"}:
        try:
            log_mtime = path.stat().st_mtime
        except OSError:
            log_mtime = None
        if log_mtime is not None:
            extra = await asyncio.to_thread(terminal_turns_since, info, log_mtime)
            if extra and not await asyncio.to_thread(has_newer_session, info):
                text += extra
    return SessionLog(session_id=session_id, text=text, truncated=truncated)


@app.post("/sessions/{session_id}/resume", response_model=SessionInfo)
async def resume_session(session_id: str, request: ResumeRequest) -> SessionInfo:
    source = sessions.get(session_id)
    source_info = source.info() if source else find_session_info(session_id)
    if not source_info:
        raise HTTPException(status_code=404, detail="unknown session")

    if source is not None and source.status == "idle" and source.accepts_follow_up():
        # A model/effort switch needs a new process (and misses the cache
        # anyway: it is per model). Wind the warm one down first so two
        # processes never share one session id.
        wanted_model = normalize_codex_model(request.codex_model)
        wanted_effort = normalize_reasoning_effort(request.reasoning_effort) if request.reasoning_effort else None
        if (wanted_model and wanted_model != source.codex_model) or (
            wanted_effort and wanted_effort != source.reasoning_effort
        ):
            source.close_stdin()
            if source.proc is not None:
                try:
                    await asyncio.to_thread(source.proc.wait, 20)
                except subprocess.TimeoutExpired:
                    await source.stop()

    if source is not None and source.accepts_follow_up():
        # The Claude process is still alive (running, parked on background
        # work, or idle after a finished turn). Two processes must never share
        # one session id, so the follow-up goes to the live process's stdin and
        # the same session continues instead of spawning `--resume`.
        source.write_user_message(request.prompt)
        await source.broadcast(
            {"type": "output", "data": f"\n[resume] follow-up queued on live session: {request.prompt[:120]}\n"}
        )
        return source.info()

    thread_id = source_info.codex_thread_id or find_codex_thread_id(session_id)
    if not thread_id:
        raise HTTPException(status_code=409, detail="session has no agent thread id yet")

    # A conversation stays on the agent that started it: thread ids are not
    # portable between Codex and Claude, so the resume ignores the client's
    # current agent toggle (and any model that belongs to the other agent).
    source_agent = normalize_agent(source_info.agent)
    requested_agent = normalize_agent(request.agent) if request.agent else source_agent
    requested_model = request.codex_model if requested_agent == source_agent else None
    # Two writers on one session would tangle it (Codex refuses outright with
    # "already has an active writer"); branch instead.
    if source_agent == "claude":
        fork_session = bool(live_claude_sessions().get(thread_id))
    else:
        home = codex_home_for_account(normalize_codex_account(request.codex_account or source_info.codex_account))
        fork_session = codex_thread_writer(home, thread_id) is not None
    child_request = StartRequest(
        prompt=request.prompt,
        fork_session=fork_session,
        cwd=source_info.cwd,
        title=request.title or f"Resume: {source_info.title or session_id}",
        resume_from=session_id,
        codex_thread_id=thread_id,
        agent=source_agent,
        reasoning_effort=request.reasoning_effort or source_info.reasoning_effort,
        codex_account=request.codex_account or source_info.codex_account,
        codex_model=requested_model or source_info.codex_model,
    )
    child_id = uuid.uuid4().hex[:12]
    try:
        child = CodexSession(child_id, child_request)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"session storage is not writable: {exc}",
        ) from exc
    try:
        since = Path(source_info.log_path).stat().st_mtime
    except OSError:
        since = None
    if since is not None:
        # Keep laptop turns visible in this conversation's phone history.
        extra = await asyncio.to_thread(terminal_turns_since, source_info, since)
        if extra:
            child.log_path.write_text(extra, encoding="utf-8")
    sessions[child_id] = child
    await child.start(request.prompt)
    return child.info()


@app.get("/external/sessions", response_model=list[ExternalSession])
async def list_external_sessions(limit: int = 40) -> list[ExternalSession]:
    return await asyncio.to_thread(discover_external_sessions, max(1, min(limit, 200)))


@app.post("/external/adopt", response_model=SessionInfo)
async def adopt_external_session(request: AdoptRequest) -> SessionInfo:
    """Give an external session a Home Agent record so the normal resume path
    (warm process, push, context meter) can continue it from its own cwd."""
    agent = normalize_agent(request.agent)
    existing = known_thread_sessions().get(request.thread_id)
    if existing:
        info = sessions[existing].info() if existing in sessions else find_session_info(existing)
        if info:
            return info
    path = await asyncio.to_thread(find_external_transcript, agent, request.thread_id)
    if not path:
        raise HTTPException(status_code=404, detail="no such session on this machine")
    described = await asyncio.to_thread(
        describe_claude_transcript if agent == "claude" else describe_codex_rollout, path
    )
    if not described:
        raise HTTPException(status_code=409, detail="session cannot be adopted (headless or empty)")
    if not Path(described.cwd).is_dir():
        raise HTTPException(status_code=409, detail=f"session directory no longer exists: {described.cwd}")
    session_id = uuid.uuid4().hex[:12]
    session_dir = DEFAULT_SESSION_ROOT / time.strftime("%Y-%m-%d") / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    if agent == "claude":
        live = live_claude_sessions().get(request.thread_id)
    else:
        writer = codex_thread_writer(default_machine_codex_home(), request.thread_id)
        live = f"pid {writer}" if writer else None
    banner = f"[adopted {agent} session {request.thread_id} from {described.cwd}]\n"
    if live:
        banner += f"[still open in {live}: replies from here continue on a fork, the original stays untouched]\n"
    history, last_reply = await asyncio.to_thread(render_external_history, agent, path)
    (session_dir / "codex.log").write_text(banner + history, encoding="utf-8")
    (session_dir / "prompt.txt").write_text(described.title, encoding="utf-8")
    # Lets the phone's Listen button read the adopted session's latest answer
    # before any turn has run here.
    if last_reply:
        (session_dir / "last_response.txt").write_text(last_reply, encoding="utf-8")
    metadata = {
        "session_id": session_id,
        "agent": agent,
        "title": described.title,
        "cwd": described.cwd,
        "started_at": time.time(),
        "codex_thread_id": request.thread_id,
        "codex_account": "machine",
        "adopted_from": str(path),
        "context_tokens": described.context_tokens,
    }
    if described.model:
        metadata["codex_model"] = described.model
    (session_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    remember_session_dir(session_id, session_dir)
    info = find_session_info(session_id)
    assert info is not None
    return info


@app.post("/sessions/{session_id}/compact", response_model=SessionInfo)
async def compact_session(session_id: str) -> SessionInfo:
    source = sessions.get(session_id)
    source_info = source.info() if source else find_session_info(session_id)
    if not source_info:
        raise HTTPException(status_code=404, detail="unknown session")
    if normalize_agent(source_info.agent) != "claude":
        # `codex exec` has no compact command; it only auto-compacts near its limit.
        raise HTTPException(status_code=409, detail="compact is only available for Claude sessions")
    if source is not None and source.status in {"running", "waiting"}:
        raise HTTPException(status_code=409, detail="wait for the current turn to finish before compacting")
    # The CLI runs slash commands sent as a user turn: warm process if there is
    # one, otherwise a `--resume` child.
    return await resume_session(session_id, ResumeRequest(prompt="/compact", title="Compact context"))


@app.post("/sessions/{session_id}/stop")
async def stop_session(session_id: str) -> dict:
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="unknown session")
    await session.stop()
    return {"ok": True}


@app.websocket("/sessions/{session_id}/ws")
async def session_ws(websocket: WebSocket, session_id: str) -> None:
    session = sessions.get(session_id)
    if not session:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=200)
    session.subscribers.add(queue)
    await websocket.send_json({"type": "status", "status": session.status, "session_id": session_id})

    async def outbound() -> None:
        while True:
            event = await queue.get()
            await websocket.send_json(event)

    async def inbound() -> None:
        while True:
            event = await websocket.receive_json()
            event_type = event.get("type")
            if event_type == "input":
                text = str(event.get("data", ""))
                if not text.endswith("\n"):
                    text += "\n"
                try:
                    await session.send_input(text)
                except HTTPException as exc:
                    await websocket.send_json({"type": "output", "data": f"\n[input ignored: {exc.detail}]\n"})
            elif event_type == "raw":
                try:
                    await session.send_input(str(event.get("data", "")))
                except HTTPException as exc:
                    await websocket.send_json({"type": "output", "data": f"\n[input ignored: {exc.detail}]\n"})
            elif event_type == "stop":
                await session.stop()

    outbound_task = asyncio.create_task(outbound())
    inbound_task = asyncio.create_task(inbound())
    try:
        done, pending = await asyncio.wait(
            {outbound_task, inbound_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            task.result()
        for task in pending:
            task.cancel()
    except WebSocketDisconnect:
        pass
    finally:
        session.subscribers.discard(queue)
