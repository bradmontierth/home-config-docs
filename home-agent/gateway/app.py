import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import websockets
from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import gate
import speech


APP_NAME = "home-agent-gateway"
LOGGER = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
HOME_CONFIG_DIR = Path(os.environ.get("HOME_AGENT_HOME_CONFIG", "/home/pi/home_config"))
SESSION_ROOT = Path(
    os.environ.get("HOME_AGENT_SESSION_ROOT", str(HOME_CONFIG_DIR / "home-agent" / "sessions"))
)
RUNNER_URL = os.environ.get("HOME_AGENT_RUNNER_URL", "http://127.0.0.1:8766")
INDEXER_URL = os.environ.get("HOME_AGENT_INDEXER_URL", "http://127.0.0.1:8818")
PARAKEET_URL = os.environ.get("HOME_AGENT_PARAKEET_URL", "http://192.168.10.187:8090")
FFMPEG_BIN = os.environ.get("HOME_AGENT_FFMPEG_BIN", "ffmpeg")
FCM_PROJECT_ID = os.environ.get("HOME_AGENT_FCM_PROJECT_ID", "")
FCM_SERVICE_ACCOUNT_JSON = os.environ.get(
    "HOME_AGENT_FCM_SERVICE_ACCOUNT_JSON",
    "/home/pi/cecret_lake/home-agent/firebase-service-account.json",
)
PUSH_REGISTRY_PATH = Path(
    os.environ.get("HOME_AGENT_PUSH_REGISTRY", str(SESSION_ROOT / "push_tokens.json"))
)
PUSH_POLL_SECONDS = max(5, int(os.environ.get("HOME_AGENT_PUSH_POLL_SECONDS", "15")))
PUSH_SCAN_SECONDS = max(15, int(os.environ.get("HOME_AGENT_PUSH_SCAN_SECONDS", "60")))
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
ANDROID_APK_PATH = Path(
    os.environ.get(
        "HOME_AGENT_ANDROID_APK_PATH",
        str(HOME_CONFIG_DIR / "home-agent-android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"),
    )
)
ALLOWED_REASONING_EFFORTS = {"low", "medium", "high", "xhigh"}
NOTIFICATION_CHANNEL_ID = "home_agent_sessions"
INBOX_ROOT = Path(os.environ.get("HOME_AGENT_INBOX_ROOT", "/home/pi/inbox"))
INBOX_MAX_BYTES = int(os.environ.get("HOME_AGENT_INBOX_MAX_MB", "100")) * 1024 * 1024
INBOX_RETENTION_DAYS = int(os.environ.get("HOME_AGENT_INBOX_RETENTION_DAYS", "60"))
INBOX_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


app = FastAPI(title=APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
push_registry_lock = asyncio.Lock()
session_monitor_tasks: dict[str, asyncio.Task] = {}
_fcm_credentials = None
_fcm_project_id: str | None = None


def require_token(request: Request) -> None:
    if not gate.allowed(request, request.method not in {"GET", "HEAD"}):
        raise HTTPException(status_code=401, detail="missing or invalid token")


def page(request: Request, name: str) -> FileResponse:
    return FileResponse(STATIC_DIR / (name if gate.allowed(request, False) else "login.html"), headers={"Cache-Control": "no-store"})


def fcm_configured() -> bool:
    return bool(resolve_fcm_project_id(silent=True) and FCM_SERVICE_ACCOUNT_JSON)


def resolve_fcm_project_id(silent: bool = False) -> str:
    global _fcm_project_id
    if _fcm_project_id is not None:
        return _fcm_project_id
    if FCM_PROJECT_ID:
        _fcm_project_id = FCM_PROJECT_ID
        return _fcm_project_id
    if not FCM_SERVICE_ACCOUNT_JSON:
        return ""
    try:
        service_account = json.loads(Path(FCM_SERVICE_ACCOUNT_JSON).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        if not silent:
            LOGGER.warning("could not read Firebase service account JSON: %s", exc)
        return ""
    _fcm_project_id = str(service_account.get("project_id") or "")
    return _fcm_project_id


def fcm_access_token_sync() -> str:
    global _fcm_credentials
    if not FCM_SERVICE_ACCOUNT_JSON:
        raise RuntimeError("HOME_AGENT_FCM_SERVICE_ACCOUNT_JSON is not set")
    if _fcm_credentials is None:
        from google.oauth2 import service_account

        _fcm_credentials = service_account.Credentials.from_service_account_file(
            FCM_SERVICE_ACCOUNT_JSON,
            scopes=[FCM_SCOPE],
        )
    if not _fcm_credentials.valid:
        from google.auth.transport.requests import Request as GoogleAuthRequest

        _fcm_credentials.refresh(GoogleAuthRequest())
    return str(_fcm_credentials.token)


def load_push_registry() -> dict:
    try:
        data = json.loads(PUSH_REGISTRY_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"tokens": {}}
    except (OSError, json.JSONDecodeError):
        LOGGER.warning("push registry is unreadable: %s", PUSH_REGISTRY_PATH)
        return {"tokens": {}}
    tokens = data.get("tokens")
    if not isinstance(tokens, dict):
        data["tokens"] = {}
    return data


def save_push_registry(data: dict) -> None:
    PUSH_REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = PUSH_REGISTRY_PATH.with_suffix(PUSH_REGISTRY_PATH.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(PUSH_REGISTRY_PATH)


async def registered_push_tokens() -> list[str]:
    async with push_registry_lock:
        registry = load_push_registry()
        return list(registry.get("tokens", {}).keys())


async def upsert_push_token(fcm_token: str, platform: str, device_label: str) -> None:
    async with push_registry_lock:
        registry = load_push_registry()
        tokens = registry.setdefault("tokens", {})
        now = time.time()
        existing = tokens.get(fcm_token) if isinstance(tokens.get(fcm_token), dict) else {}
        tokens[fcm_token] = {
            "platform": platform or "android",
            "device_label": device_label or "Android device",
            "registered_at": existing.get("registered_at") or now,
            "updated_at": now,
        }
        save_push_registry(registry)


async def delete_push_token(fcm_token: str) -> bool:
    async with push_registry_lock:
        registry = load_push_registry()
        tokens = registry.setdefault("tokens", {})
        existed = fcm_token in tokens
        tokens.pop(fcm_token, None)
        save_push_registry(registry)
        return existed


async def send_fcm_to_token(fcm_token: str, title: str, body: str, data: dict[str, str]) -> str:
    project_id = resolve_fcm_project_id()
    if not project_id or not FCM_SERVICE_ACCOUNT_JSON:
        LOGGER.info("FCM is not configured; skipping push notification")
        return "skipped"
    access_token = await asyncio.to_thread(fcm_access_token_sync)
    message_data = {key: str(value) for key, value in data.items()}
    message_data["notification_title"] = title
    message_data["notification_body"] = body
    payload = {
        "message": {
            "token": fcm_token,
            "data": message_data,
            "android": {
                "priority": "HIGH",
            },
        }
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json=payload,
        )
    if response.is_success:
        return "sent"
    text = response.text
    if response.status_code in {400, 404} and "UNREGISTERED" in text:
        return "unregistered"
    LOGGER.warning("FCM send failed for token hash %s: %s", hash(fcm_token), text)
    return "failed"


async def send_push_notification(title: str, body: str, data: dict[str, str]) -> bool:
    tokens = await registered_push_tokens()
    if not tokens:
        return False
    sent = False
    for fcm_token in tokens:
        try:
            result = await send_fcm_to_token(fcm_token, title, body, data)
        except Exception as exc:
            LOGGER.warning("FCM send raised for token hash %s: %s", hash(fcm_token), exc)
            continue
        if result == "sent":
            sent = True
        elif result == "unregistered":
            await delete_push_token(fcm_token)
    return sent


# "quick" = small fixes from the phone, terse replies. "deep" = planning/design/
# serious builds: full-length answers, often listened to as audio while driving.
PROMPT_MODES = {"quick", "deep"}
MODE_STYLE = {
    "quick": "I am on my phone. Keep progress updates concise and clear.",
    "deep": (
        "I am on my phone, but this is a deep-work session (planning, design, or a substantial build), "
        "so do not compress your answers for a small screen. When you lay out a plan, findings, or "
        "trade-offs, write them in full the way you would at a desk: the complete reasoning, specifics "
        "and numbers, and what you verified versus what you only suspect. I often listen to replies as "
        "audio while driving, so prefer flowing, well-organized prose over terse bullets and tables. "
        "Unconstrained is not padded: say everything that matters once. Progress updates while you "
        "work can stay short."
    ),
}


def normalize_mode(value: object) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in PROMPT_MODES else "quick"


def modes_path() -> Path:
    return SESSION_ROOT / "_modes.json"


def read_modes() -> dict:
    try:
        data = json.loads(modes_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def remember_mode(conversation_id: str, mode: str) -> None:
    if not conversation_id:
        return
    modes = read_modes()
    modes[conversation_id] = mode
    modes_path().write_text(json.dumps(modes, indent=2) + "\n", encoding="utf-8")


def build_prompt(transcript: str, mode: str = "quick") -> str:
    return f"""You are helping with my home automation and home lab.

Working directory:
{HOME_CONFIG_DIR}

Read the markdown guides in this folder first and use them as the source of truth for hostnames, SSH targets, service ownership, troubleshooting paths, and operational constraints.

{MODE_STYLE[mode]} Investigate freely with read-only commands. Before disruptive actions such as service restarts, config edits, SSH changes, package installs, destructive commands, or broad filesystem changes, state the proposed action and wait for explicit approval.

When you need phone approval, end your message with exactly this marker on its own line:
AWAITING_PHONE_APPROVAL: <short action summary>

User request transcribed from voice:
{transcript.strip()}
"""


def session_dir(session_id: str) -> Path:
    path = SESSION_ROOT / time.strftime("%Y-%m-%d") / session_id
    path.mkdir(parents=True, exist_ok=True)
    return path


async def run_ffmpeg(input_path: Path, output_path: Path) -> None:
    if shutil.which(FFMPEG_BIN) is None:
        raise HTTPException(status_code=500, detail=f"ffmpeg not found: {FFMPEG_BIN}")
    proc = await asyncio.create_subprocess_exec(
        FFMPEG_BIN,
        "-y",
        "-i",
        str(input_path),
        "-ar",
        "16000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise HTTPException(
            status_code=422,
            detail={"message": "audio conversion failed", "ffmpeg": stderr.decode("utf-8", "replace")},
        )


async def transcribe_wav(wav_path: Path) -> dict:
    url = f"{PARAKEET_URL.rstrip('/')}/parakeet/transcribe?chunk_seconds=300&context_seconds=2"
    wav_bytes = wav_path.read_bytes()
    async with httpx.AsyncClient(timeout=300.0) as client:
        try:
            response = await client.post(url, content=wav_bytes, headers={"Content-Type": "audio/wav"})
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=502,
                detail={"message": "Parakeet transcription request failed", "url": url, "error": str(exc)},
            ) from exc
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail={"message": "Parakeet transcription failed", "status": response.status_code, "body": response.text},
        )
    try:
        payload = response.json()
    except json.JSONDecodeError:
        payload = {"text": response.text}
    return payload


def extract_text(payload: dict) -> str:
    # Segments first: Parakeet sometimes returns a raw NeMo Hypothesis repr for one
    # chunk (seen 2026-11-02 on a 4 s silent tail after 600 s), and it ends up inside
    # the joined text fields too. Cleaning each segment separately keeps the others.
    if isinstance(payload.get("segments"), list):
        parts = []
        for segment in payload["segments"]:
            if isinstance(segment, dict) and isinstance(segment.get("text"), str):
                part = normalize_transcript_text(segment["text"])
                if part:
                    parts.append(part)
        if parts:
            return " ".join(parts).strip()
    for key in ("text", "transcript", "transcript_text", "result"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            cleaned = normalize_transcript_text(value)
            if cleaned:
                return cleaned
    if "segments" in payload or any(k in payload for k in ("text", "transcript", "transcript_text", "result")):
        return ""  # recognised response, just no speech
    return json.dumps(payload, indent=2)


HYPOTHESIS_TEXT_RE = re.compile(r"\btext='([^']*)'")


def normalize_transcript_text(value: str) -> str:
    """Replace a leaked `Hypothesis(...)` repr with its text field, keeping any
    real transcript before it. The repr has no reliable end marker, so anything
    after it in the same string is dropped (segment-wise cleaning avoids that)."""
    value = value.strip()
    start = value.find("Hypothesis(")
    if start < 0:
        return value
    before = value[:start].strip()
    match = HYPOTHESIS_TEXT_RE.search(value, start)
    inner = match.group(1).strip() if match else ""
    return " ".join(part for part in (before, inner) if part)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> FileResponse:
    return page(request, "index.html")


@app.post("/api/login")
async def login(request: Request) -> JSONResponse:
    try:
        password = (await request.json()).get("password")
    except (ValueError, AttributeError):
        password = None
    if not gate.same_origin(request) or not isinstance(password, str) or not gate.password_ok(password, request.client.host):
        raise HTTPException(status_code=401, detail="wrong password")
    response = JSONResponse({"ok": True})
    response.set_cookie(gate.COOKIE, gate.new_cookie(), max_age=gate.DAYS * 86400, httponly=True, samesite="lax")
    return response


@app.get("/health")
async def health(request: Request) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=5.0) as client:
        runner = await client.get(f"{RUNNER_URL.rstrip('/')}/health")
    return {"ok": True, "service": APP_NAME, "runner": runner.json()}


@app.get("/api/android-apk")
async def download_android_apk(request: Request) -> FileResponse:
    require_token(request)
    if not ANDROID_APK_PATH.is_file():
        raise HTTPException(status_code=404, detail=f"APK not found: {ANDROID_APK_PATH}")
    return FileResponse(
        ANDROID_APK_PATH,
        media_type="application/vnd.android.package-archive",
        filename="home-agent-debug.apk",
    )


@app.post("/api/devices/register")
async def register_device(request: Request) -> dict:
    require_token(request)
    body = await request.json()
    fcm_token = str(body.get("fcm_token") or body.get("token") or "").strip()
    if not fcm_token:
        raise HTTPException(status_code=400, detail="fcm_token is required")
    platform = str(body.get("platform") or "android").strip()[:40]
    device_label = str(body.get("device_label") or "Android device").strip()[:120]
    await upsert_push_token(fcm_token, platform, device_label)
    return {
        "ok": True,
        "registered": True,
        "push_enabled": fcm_configured(),
    }


@app.post("/api/devices/unregister")
async def unregister_device(request: Request) -> dict:
    require_token(request)
    body = await request.json()
    fcm_token = str(body.get("fcm_token") or body.get("token") or "").strip()
    if not fcm_token:
        raise HTTPException(status_code=400, detail="fcm_token is required")
    removed = await delete_push_token(fcm_token)
    return {"ok": True, "removed": removed}


@app.get("/api/codex/accounts")
async def list_codex_accounts(request: Request) -> list[dict]:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/codex/accounts")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/codex/accounts/{account_id}/label")
async def update_codex_account_label(request: Request, account_id: str) -> dict:
    require_token(request)
    body = await request.json()
    label = str(body.get("label") or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="label is required")
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{RUNNER_URL.rstrip('/')}/codex/accounts/{account_id}/label",
            json={"label": label},
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/codex/accounts/{account_id}/login")
async def start_codex_account_login(request: Request, account_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{RUNNER_URL.rstrip('/')}/codex/accounts/{account_id}/login")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.get("/api/codex/accounts/{account_id}/login/{login_session_id}")
async def get_codex_account_login(request: Request, account_id: str, login_session_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{RUNNER_URL.rstrip('/')}/codex/accounts/{account_id}/login/{login_session_id}"
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/codex/accounts/{account_id}/login/{login_session_id}/cancel")
async def cancel_codex_account_login(request: Request, account_id: str, login_session_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{RUNNER_URL.rstrip('/')}/codex/accounts/{account_id}/login/{login_session_id}/cancel"
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.get("/api/codex/models")
async def list_codex_models(request: Request) -> list[dict]:
    require_token(request)
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/codex/models")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.get("/api/claude/models")
async def list_claude_models(request: Request, refresh: bool = False) -> list[dict]:
    require_token(request)
    async with httpx.AsyncClient(timeout=45.0) as client:
        response = await client.get(
            f"{RUNNER_URL.rstrip('/')}/claude/models", params={"refresh": str(refresh).lower()}
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/transcribe")
async def transcribe(request: Request, audio: UploadFile = File(...)) -> dict:
    require_token(request)
    sid = uuid.uuid4().hex[:12]
    path = session_dir(sid)
    suffix = Path(audio.filename or "input.webm").suffix or ".webm"
    original = path / f"source{suffix}"
    wav = path / "input.wav"
    original.write_bytes(await audio.read())
    await run_ffmpeg(original, wav)
    payload = await transcribe_wav(wav)
    text = extract_text(payload)
    (path / "transcript.txt").write_text(text + "\n", encoding="utf-8")
    (path / "parakeet.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {"session_seed": sid, "text": text}


@app.post("/api/sessions")
async def start_session(request: Request) -> dict:
    require_token(request)
    body = await request.json()
    transcript = str(body.get("text", "")).strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="text is required")
    agent = normalize_agent(body.get("agent"))
    reasoning_effort = normalize_reasoning_effort(body.get("reasoning_effort"))
    codex_account = normalize_codex_account(body.get("codex_account"))
    codex_model = normalize_codex_model(body.get("codex_model"))
    mode = normalize_mode(body.get("mode"))
    prompt = build_prompt(transcript, mode)
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{RUNNER_URL.rstrip('/')}/sessions",
            json={
                "prompt": prompt,
                "cwd": str(HOME_CONFIG_DIR),
                "title": transcript[:80],
                "agent": agent,
                "reasoning_effort": reasoning_effort,
                "codex_account": codex_account,
                "codex_model": codex_model,
            },
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    payload = response.json()
    remember_mode(str(payload.get("root_session_id") or payload.get("session_id") or ""), mode)
    if str(payload.get("status") or "") in {"starting", "running", "waiting"}:
        schedule_session_monitor(str(payload.get("session_id") or ""))
    return payload


@app.get("/api/sessions")
async def list_sessions(request: Request, limit: int = 400) -> list[dict]:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions", params={"limit": limit})
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    names = await chat_names()
    return [with_chat_name(enrich_session_info(item), names) for item in response.json()]


_names: dict[str, dict] = {}
_names_read_at = 0.0


async def chat_names() -> dict[str, dict]:
    """Indexer names by conversation root. Names are a nicety: when the indexer
    is down, keep the last ones (or none) and never fail the caller."""
    global _names, _names_read_at
    if time.monotonic() - _names_read_at > 3:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{INDEXER_URL}/names")
            response.raise_for_status()
            _names = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            LOGGER.warning("chat names unavailable: %s", exc)
        _names_read_at = time.monotonic()
    return _names


def with_chat_name(info: dict, names: dict[str, dict]) -> dict:
    name = names.get(str(info.get("root_session_id") or info.get("session_id") or ""))
    return {**info, "display_title": name["title"]} if name else info


async def runner_sessions() -> list[dict]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions", params={"limit": 100000})
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return [enrich_session_info(item) for item in response.json()]


@app.get("/api/conversations")
async def list_conversations(request: Request) -> list[dict]:
    """Every conversation, newest first: its latest session plus name and count."""
    require_token(request)
    groups: dict[str, list[dict]] = {}
    for item in await runner_sessions():
        groups.setdefault(str(item.get("root_session_id") or item["session_id"]), []).append(item)
    names = await chat_names()
    rows = []
    for root_id, items in groups.items():
        latest = max(items, key=lambda item: item.get("started_at") or 0)
        row = with_chat_name({**latest, "root_session_id": root_id}, names)
        for bulky in ("log_path", "preview", "cwd", "latest_title"):
            row.pop(bulky, None)
        row["title"] = str(row.get("title") or "")[:120]
        row["session_count"] = len(items)
        row["summary"] = (names.get(root_id) or {}).get("summary", "")
        rows.append(row)
    return sorted(rows, key=lambda row: row.get("started_at") or 0, reverse=True)


@app.get("/api/conversations/{root_id}/sessions")
async def list_conversation_sessions(request: Request, root_id: str) -> list[dict]:
    require_token(request)
    items = [item for item in await runner_sessions() if item.get("root_session_id") == root_id]
    return sorted(items, key=lambda item: item.get("started_at") or 0, reverse=True)


async def call_indexer(method: str, path: str, timeout: float, **kwargs) -> object:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(method, f"{INDEXER_URL}{path}", **kwargs)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"chat index unavailable: {exc!r}")
    if response.status_code >= 400:
        raise HTTPException(status_code=response.status_code, detail=response.text)
    return response.json()


@app.get("/api/search")
async def search_chats(request: Request, q: str, smart: bool = False) -> list[dict]:
    """Keyword hits at once, or (smart) the model's picks a few seconds later."""
    require_token(request)
    return await call_indexer("GET", "/search/smart" if smart else "/search", 60.0 if smart else 10.0, params={"q": q[:300]})


@app.post("/api/conversations/{root_id}/name")
async def rename_conversation(request: Request, root_id: str) -> dict:
    global _names_read_at
    require_token(request)
    if not re.fullmatch(r"[A-Za-z0-9:_-]+", root_id):
        raise HTTPException(status_code=400, detail="invalid conversation id")
    body = await request.json()
    result = await call_indexer("POST", f"/chats/{root_id}/name", 10.0, json={"title": str(body.get("title") or "")})
    _names_read_at = 0.0
    return result


def enrich_session_info(info: dict) -> dict:
    # The runner already resolves the conversation root, title and preview
    # (from its in-memory index); redoing it here walked every resume chain
    # with a glob per hop and doubled the cost of a list.
    if info.get("display_title") and info.get("root_session_id"):
        enriched = dict(info)
        enriched.setdefault("latest_title", enriched.get("title"))
        enriched.setdefault("preview", "")
        enriched.setdefault("agent", "codex")
        return enriched
    session_id = str(info.get("session_id") or "")
    metadata = read_session_metadata(session_id)
    root_id, display_title, preview = session_display_context(session_id, metadata or info)
    enriched = dict(info)
    enriched.setdefault("latest_title", enriched.get("title"))
    enriched["display_title"] = display_title
    enriched["preview"] = preview
    enriched["root_session_id"] = root_id
    enriched.setdefault("agent", (metadata or {}).get("agent") or "codex")
    enriched.setdefault("reasoning_effort", (metadata or {}).get("reasoning_effort"))
    enriched.setdefault("codex_account", (metadata or {}).get("codex_account"))
    enriched.setdefault("codex_model", (metadata or {}).get("codex_model"))
    return enriched


def normalize_reasoning_effort(value: object) -> str | None:
    if value is None:
        return None
    effort = str(value).strip().lower()
    if not effort:
        return None
    if effort == "extra_high":
        effort = "xhigh"
    if effort not in ALLOWED_REASONING_EFFORTS:
        raise HTTPException(status_code=400, detail=f"invalid reasoning_effort: {value}")
    return effort


def normalize_agent(value: object) -> str | None:
    if value is None:
        return None
    agent = str(value).strip().lower()
    if not agent:
        return None
    if agent not in {"codex", "claude"}:
        raise HTTPException(status_code=400, detail=f"invalid agent: {value}")
    return agent


def normalize_codex_account(value: object) -> str | None:
    if value is None:
        return None
    account = str(value).strip().lower()
    if not account:
        return None
    if not re.fullmatch(r"[a-z0-9_-]+", account):
        raise HTTPException(status_code=400, detail=f"invalid codex_account: {value}")
    return account


def normalize_codex_model(value: object) -> str | None:
    if value is None:
        return None
    model = str(value).strip()
    if not model:
        return None
    if not re.fullmatch(r"[A-Za-z0-9._:/+\[\]-]+", model):
        raise HTTPException(status_code=400, detail=f"invalid codex_model: {value}")
    return model


def session_display_context(session_id: str, metadata: dict) -> tuple[str, str, str]:
    chain = session_metadata_chain(session_id, metadata)
    root_metadata = chain[-1][1] if chain else metadata
    root_id = str(root_metadata.get("session_id") or (chain[-1][0] if chain else session_id))
    root_prompt = prompt_request_preview(session_dir_for_id(root_id))
    root_title = root_prompt or clean_session_title(root_metadata.get("title"))
    current_title = clean_session_title(metadata.get("title"))
    display_title = root_title or current_title or session_id
    preview_parts = []
    if current_title and not titles_match(current_title, display_title):
        preview_parts.append(f"Latest: {current_title}")
    return root_id, display_title, "  ".join(preview_parts)


def titles_match(first: str, second: str) -> bool:
    return first == second or first.startswith(second[:80]) or second.startswith(first[:80])


def session_metadata_chain(session_id: str, metadata: dict) -> list[tuple[str, dict]]:
    chain: list[tuple[str, dict]] = [(session_id, metadata)]
    seen = {session_id}
    parent_id = metadata.get("resume_from")
    while isinstance(parent_id, str) and parent_id and parent_id not in seen:
        parent_metadata = read_session_metadata(parent_id)
        if not parent_metadata:
            break
        seen.add(parent_id)
        chain.append((parent_id, parent_metadata))
        parent_id = parent_metadata.get("resume_from")
    return chain


def read_session_metadata(session_id: str) -> dict | None:
    path = next(SESSION_ROOT.glob(f"*/{session_id}/metadata.json"), None)
    if not path:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def session_dir_for_id(session_id: str) -> Path | None:
    path = next(SESSION_ROOT.glob(f"*/{session_id}/metadata.json"), None)
    return path.parent if path else None


def clean_session_title(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip()


def prompt_request_preview(session_dir: Path | None) -> str:
    if not session_dir:
        return ""
    try:
        text = (session_dir / "prompt.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    marker = "User request transcribed from voice:"
    if marker in text:
        text = text.split(marker, 1)[1]
    return clean_session_title(text)[:240]


def session_push_state_path(session_id: str) -> Path:
    existing_dir = session_dir_for_id(session_id)
    if existing_dir:
        return existing_dir / "push_state.json"
    return SESSION_ROOT / "_push_state" / f"{session_id}.json"


def read_sent_push_events(session_id: str) -> set[str]:
    path = session_push_state_path(session_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return set()
    events = data.get("sent_events")
    if not isinstance(events, list):
        return set()
    return {str(event) for event in events}


def mark_push_event_sent(session_id: str, event_type: str) -> None:
    path = session_push_state_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    sent_events = read_sent_push_events(session_id)
    sent_events.add(event_type)
    path.write_text(
        json.dumps({"session_id": session_id, "sent_events": sorted(sent_events)}, indent=2) + "\n",
        encoding="utf-8",
    )


def schedule_session_monitor(session_id: str) -> None:
    if not session_id:
        return
    existing = session_monitor_tasks.get(session_id)
    if existing and not existing.done():
        return
    session_monitor_tasks[session_id] = asyncio.create_task(monitor_session_for_push(session_id))


async def fetch_runner_session_info(session_id: str) -> dict | None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}")
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        LOGGER.warning("runner session info failed for %s: %s", session_id, response.text)
        return None
    return response.json()


async def fetch_runner_session_log_text(session_id: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}/log",
            params={"max_chars": 200000},
        )
    if response.status_code >= 400:
        LOGGER.warning("runner session log failed for %s: %s", session_id, response.text)
        return ""
    return str(response.json().get("text") or "")


# The marker as the agent writes it: at the start of a line, with a real
# summary. The prompt itself contains "AWAITING_PHONE_APPROVAL: <short action
# summary>" and the runner echoes the prompt into the log, so a plain substring
# check fires on every new session.
APPROVAL_MARKER_RE = re.compile(r"^[ \t>*_]*AWAITING_PHONE_APPROVAL:[ \t]*(?!<short action summary>)(\S.*)$", re.MULTILINE)


def approval_summary(reply: str) -> str | None:
    match = None
    for match in APPROVAL_MARKER_RE.finditer(reply):
        pass
    return match.group(1).strip().strip("*_`").strip() if match else None


def session_reply_text(session_id: str) -> str:
    directory = session_dir_for_id(session_id)
    if not directory:
        return ""
    return speech.latest_reply(directory / "codex.log", directory / "last_response.txt")


async def push_session_event(session_info: dict, event_type: str, summary: str | None = None) -> bool:
    session_info = with_chat_name(session_info, await chat_names())
    session_id = str(session_info.get("session_id") or "")
    root_id = str(session_info.get("root_session_id") or session_id)
    title = str(session_info.get("display_title") or session_info.get("title") or session_id)
    if event_type == "approval_needed":
        notification_title = "Home Agent needs approval"
        body = f"Approve? {summary}"[:240] if summary else "Tap to reopen and reconnect this session."
    elif event_type == "finished":
        notification_title = "Home Agent finished"
        body = "Tap to review the latest response."
    else:
        notification_title = "Home Agent failed"
        body = "Tap to review the failed session."
    return await send_push_notification(
        notification_title,
        body,
        {
            "session_id": session_id,
            "event_type": event_type,
            "root_session_id": root_id,
            "title": title[:200],
        },
    )


async def monitor_session_for_push(session_id: str) -> None:
    try:
        while True:
            session_info = await fetch_runner_session_info(session_id)
            if not session_info:
                return
            status = str(session_info.get("status") or "")
            # A kept-alive Claude session serves many turns on one session id
            # ("idle" = turn finished, process warm for a follow-up), so pushes
            # are keyed per turn, not once per session. An approval request ends
            # the turn, so it is decided here from the final reply and replaces
            # that turn's "finished" push.
            turn = int(session_info.get("turn") or 0)
            finished_key = f"finished:{turn}" if turn else "finished"
            approval_key = f"approval:{turn}" if turn else "approval"
            turn_done = status == "idle" or (status == "exited" and session_info.get("returncode") == 0)
            if turn_done:
                sent = read_sent_push_events(session_id)
                if finished_key not in sent and approval_key not in sent:
                    asyncio.create_task(prerender_speech(session_id))
                    summary = approval_summary(session_reply_text(session_id))
                    if summary:
                        if await push_session_event(session_info, "approval_needed", summary):
                            mark_push_event_sent(session_id, approval_key)
                    elif await push_session_event(session_info, "finished"):
                        mark_push_event_sent(session_id, finished_key)
                return
            if status == "exited":
                if "failed" not in read_sent_push_events(session_id):
                    if await push_session_event(session_info, "failed"):
                        mark_push_event_sent(session_id, "failed")
                return
            if status not in {"starting", "running", "waiting"}:
                return
            await asyncio.sleep(PUSH_POLL_SECONDS)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        LOGGER.warning("session push monitor failed for %s: %s", session_id, exc)
    finally:
        current = session_monitor_tasks.get(session_id)
        if current is asyncio.current_task():
            session_monitor_tasks.pop(session_id, None)


async def scan_running_sessions_once() -> None:
    # Only sessions the runner holds in memory can be running; /sessions/live
    # answers from memory instead of reading 200 records off disk every minute.
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions/live")
        if response.status_code == 404:
            response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions", params={"limit": 200})
    if response.status_code >= 400:
        LOGGER.warning("runner session scan failed: %s", response.text)
        return
    for session_info in response.json():
        if str(session_info.get("status") or "") in {"starting", "running", "waiting"}:
            schedule_session_monitor(str(session_info.get("session_id") or ""))


async def scan_running_sessions_loop() -> None:
    while True:
        try:
            await scan_running_sessions_once()
        except Exception as exc:
            LOGGER.warning("running session scan failed: %s", exc)
        await asyncio.sleep(PUSH_SCAN_SECONDS)


@app.on_event("startup")
async def start_push_monitoring() -> None:
    asyncio.create_task(scan_running_sessions_loop())


@app.get("/api/sessions/{session_id}")
async def get_session(request: Request, session_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    payload = response.json()
    if str(payload.get("status") or "") in {"starting", "running", "waiting"}:
        schedule_session_monitor(str(payload.get("session_id") or ""))
    return with_chat_name(payload, await chat_names())


@app.get("/api/sessions/{session_id}/log")
async def get_session_log(request: Request, session_id: str, max_chars: int = 200000) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}/log",
            params={"max_chars": max_chars},
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/sessions/{session_id}/resume")
async def resume_session(request: Request, session_id: str) -> dict:
    require_token(request)
    body = await request.json()
    prompt = str(body.get("text") or body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="text is required")
    agent = normalize_agent(body.get("agent"))
    reasoning_effort = normalize_reasoning_effort(body.get("reasoning_effort"))
    codex_account = normalize_codex_account(body.get("codex_account"))
    codex_model = normalize_codex_model(body.get("codex_model"))
    if body.get("mode"):
        # The style preamble is only sent at session start, so a mode switch
        # mid-conversation rides along on the follow-up that made it.
        mode = normalize_mode(body.get("mode"))
        source_info = await fetch_runner_session_info(session_id) or {}
        conversation_id = str(source_info.get("root_session_id") or session_id)
        previous = read_modes().get(conversation_id, "quick")
        if mode != previous:
            prompt = f"[Reply style from now on: {MODE_STYLE[mode]}]\n\n{prompt}"
            remember_mode(conversation_id, mode)
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}/resume",
            json={
                "prompt": prompt,
                "title": prompt[:80],
                "agent": agent,
                "reasoning_effort": reasoning_effort,
                "codex_account": codex_account,
                "codex_model": codex_model,
            },
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    payload = response.json()
    schedule_session_monitor(str(payload.get("session_id") or ""))
    return payload


speech_jobs: dict[str, speech.SpeechJob] = {}
# The long-form voice renders slower than real time, so a render that starts at
# the Listen tap can never get ahead. While Listen is in use, every finished reply
# starts rendering at once; by the time the push is opened it has a head start.
SPEECH_PRERENDER_WINDOW_S = 3 * 3600
LAST_LISTEN_MARK = SESSION_ROOT / "_last_listen"  # its mtime, so the window survives a restart
# ExoPlayer drops a progressive stream that is silent for 8 s, and rendering
# delivers audio in paragraph-sized bursts, so a little is held back to drip.
# The drip has to outlast the longest gap between pieces: a 900-character paragraph
# takes about a minute to render. 12 KB at 256 B every 2 s lasts about 95 s, and
# costs the listener only 1.5 s of buffer.
SPEECH_STREAM_RESERVE = 12 * 1024
SPEECH_STREAM_DRIP = 256
SPEECH_STREAM_DRIP_EVERY_S = 2.0
SPEECH_BYTES_PER_S = 8000  # 64 kbps CBR
SPEECH_RESUME_OVERLAP_S = 3.0
SPEECH_RESUME_MIN_S = 15.0  # a rewind to the start this early is honoured
SPEECH_AUTO_WAIT_S = 15.0  # Auto waits this long at most for the long-form voice to get ahead
SPEECH_PREMIUM_WAIT_S = 120.0  # forced long-form voice: wait to play through without a pause, this long at most
# Each group must land this far ahead of the listener: the stream's held-back reserve
# (1.5 s), ExoPlayer's re-buffer before it resumes, and some GPU jitter. 1 s cut it to
# a ~1 s blip in the 2026-11-12 test. Verification re-renders (2-6x the audio length)
# are skipped by the long-form service once playback is under way (retry_deadline_s),
# so they no longer need slack here; before playback starts the wait absorbs them.
SPEECH_PREMIUM_SLACK_S = 8.0


async def reply_paragraphs(directory: Path) -> list[str]:
    reply = speech.latest_reply(directory / "codex.log", directory / "last_response.txt")
    return await speech.speakable_reply(reply, directory) if reply else []


def ensure_speech_job(directory: Path, paragraphs: list[str], backend: speech.Backend, fast_start: bool) -> tuple[speech.SpeechJob | None, Path]:
    """The finished file's path, plus the job rendering it when it is not there yet."""
    out = speech.speech_path(directory, "\n".join(paragraphs), backend.cache_voice)
    if not paragraphs or out.exists():
        return None, out
    for name in [name for name, finished in speech_jobs.items() if finished.done and name != out.name]:
        del speech_jobs[name]  # open streams keep their own reference
    job = speech_jobs.get(out.name)
    if job is None or job.done:
        job = speech_jobs[out.name] = speech.SpeechJob(paragraphs, out, backend, fast_start)
    return job, out


async def prerender_speech(session_id: str) -> None:
    if not LAST_LISTEN_MARK.exists() or time.time() - LAST_LISTEN_MARK.stat().st_mtime > SPEECH_PRERENDER_WINDOW_S:
        return
    try:
        await asyncio.sleep(2)  # let the runner finish writing the reply
        directory = session_dir_for_id(session_id)
        if directory:
            paragraphs = await reply_paragraphs(directory)
            ensure_speech_job(directory, paragraphs, await speech.pick_backend(), fast_start=False)
    except Exception as exc:
        LOGGER.warning("speech pre-render failed for %s: %s", session_id, exc)


@app.post("/api/sessions/{session_id}/speak")
async def speak_session_reply(request: Request, session_id: str, voice: str = "auto") -> dict:
    """Render the session's latest reply as audio; cached per reply text and voice.

    Returns as soon as there is something to play: the audio URL streams the
    rest while it renders, and serves the finished file (seekable) afterwards.
    voice: premium = the long-form voice, pauses and all; fast = the router's
    voice; auto = the long-form voice only when its render is finished or far
    enough ahead to play through, else the fast voice now while the long-form
    render carries on for a later Listen.
    """
    require_token(request)
    directory = session_dir_for_id(session_id)
    if not directory:
        raise HTTPException(status_code=404, detail="unknown session")
    if voice not in ("auto", "premium", "fast"):
        raise HTTPException(status_code=400, detail="voice must be auto, premium or fast")
    LAST_LISTEN_MARK.touch()
    paragraphs = await reply_paragraphs(directory)
    if not paragraphs:
        raise HTTPException(status_code=409, detail="this session has no finished reply to read yet")
    backend = speech.fast_backend() if voice == "fast" else await speech.pick_backend()
    reason = None
    if voice == "auto" and backend.slow:
        premium, _ = ensure_speech_job(directory, paragraphs, backend, fast_start=False)
        if premium is not None:
            premium.listened = True  # the reply on screen renders ahead of other sessions' pre-renders
            await speech.BREEZE_TURNS.nudge()
        eta = premium.group_eta_s() if premium is not None and not premium.can_play_through() else None
        if eta is not None and eta <= SPEECH_AUTO_WAIT_S:
            # The group being rendered lands soon and may put the long-form voice far
            # enough ahead: worth a few seconds of "Preparing..." over a voice change.
            deadline = time.monotonic() + SPEECH_AUTO_WAIT_S
            while not premium.can_play_through() and not premium.done and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
        if premium is not None and not premium.can_play_through():
            reason = f"long-form voice {int(100 * premium.done_chars / max(premium.total_chars, 1))}% rendered, not far enough ahead"
            backend = speech.fast_backend()
    elif voice == "premium" and backend.slow:
        # Forced long-form voice: start only once playback will not catch up with
        # rendering (a stall mid-reply is worse than a longer "Preparing..."), and
        # render in batches from the start since a fast first piece is no use here.
        premium, _ = ensure_speech_job(directory, paragraphs, backend, fast_start=False)
        if premium is not None:
            premium.listened = True
            await speech.BREEZE_TURNS.nudge()
            deadline = time.monotonic() + SPEECH_PREMIUM_WAIT_S
            while not premium.done and not premium.can_play_through(SPEECH_PREMIUM_SLACK_S) and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
            LOGGER.warning("speak %s (premium): starting at %d%% rendered, play-through %s",
                        session_id, int(100 * premium.done_chars / max(premium.total_chars, 1)),
                        premium.done or premium.can_play_through(SPEECH_PREMIUM_SLACK_S))
    elif voice != "fast" and not backend.slow:
        reason = "long-form voice unavailable"
    job, out = ensure_speech_job(directory, paragraphs, backend, fast_start=True)
    known = speech_jobs.get(out.name)
    if known is not None:
        known.stream_started, known.stream_sent = None, 0  # a Listen tap plays from the top
        known.stream_anchor_byte, known.stream_anchor_t = 0, time.monotonic()
        known.listened = True
        await speech.BREEZE_TURNS.nudge()
    if job is not None:
        await job.first_audio.wait()
        if job.error:
            speech_jobs.pop(out.name, None)
            raise HTTPException(status_code=502, detail=f"speech rendering failed: {job.error}")
    if reason:
        LOGGER.info("speak %s (%s): fast voice, %s", session_id, voice, reason)
    return {
        "session_id": session_id,
        "audio": f"/api/sessions/{session_id}/speech/{out.name}",
        "chars": sum(len(p) for p in paragraphs),
        "preview": paragraphs[0][:160],
        "voice": backend.voice,
        "premium": backend.slow,
        "reason": reason,
        "streaming": not out.exists(),
    }


async def _stream_growing_speech(job: speech.SpeechJob, start: int):
    with open(job.part if job.part.exists() else job.out, "rb") as handle:  # the handle survives the final rename
        handle.seek(start)
        sent = start
        while True:
            finished = job.done
            available = os.fstat(handle.fileno()).st_size - sent
            if finished:
                sendable = available
            else:
                sendable = max(available - SPEECH_STREAM_RESERVE, 0) or min(available, SPEECH_STREAM_DRIP)
            if sendable:
                data = handle.read(min(sendable, 64 * 1024))
                sent += len(data)
                job.stream_sent = max(job.stream_sent, sent)
                yield data
                if finished or available - len(data) > SPEECH_STREAM_RESERVE:
                    continue
            if finished:
                return
            await asyncio.sleep(SPEECH_STREAM_DRIP_EVERY_S if available else 0.25)


@app.get("/api/sessions/{session_id}/speech/{name}")
async def get_session_speech(request: Request, session_id: str, name: str):
    require_token(request)
    directory = session_dir_for_id(session_id)
    if not directory or not re.fullmatch(r"speech-[0-9a-f]{16}\.mp3", name):
        raise HTTPException(status_code=404, detail="no such audio")
    job = speech_jobs.get(name)
    streaming = job is not None and job.stream_started is not None and not job.error
    if (directory / name).exists() and not streaming:
        return FileResponse(directory / name, media_type="audio/mpeg")
    if job is None or job.error or not (job.part.exists() or job.out.exists()):
        raise HTTPException(status_code=404, detail="no such audio")
    start = 0
    requested = re.fullmatch(r"bytes=(\d+)-", request.headers.get("range", ""))
    source = job.part if job.part.exists() else job.out
    now = time.monotonic()
    if requested:
        start = min(int(requested.group(1)), source.stat().st_size)
    if job.stream_started is not None and start <= speech.mp3_first_frame(source):
        # ExoPlayer cannot resume a stream of unknown length: after a stall or a
        # network error, and for any seek it cannot map to a byte, it asks again
        # from the first audio frame (with or without a Range header) and would
        # replay the reply from the top (2026-11-12: intro heard three times).
        # Hand it the audio from about where it was listening instead, unless it
        # is still near the start, where a rewind is plausibly meant.
        played = job.stream_anchor_byte + (now - job.stream_anchor_t - SPEECH_RESUME_OVERLAP_S) * SPEECH_BYTES_PER_S
        played = int(max(min(played, job.stream_sent), 0))
        if played > SPEECH_RESUME_MIN_S * SPEECH_BYTES_PER_S:
            start = speech.mp3_frame_offset(source, played)
            LOGGER.warning("speech stream for %s rewound to the start; resuming at byte %d of %d sent", name, start, job.stream_sent)
    elif requested:
        LOGGER.info("speech stream for %s: range from byte %d of %d", name, start, source.stat().st_size)
    if job.stream_started is None:
        job.stream_started = now
    job.stream_anchor_byte, job.stream_anchor_t = start, now
    headers = {"Cache-Control": "no-store", "Accept-Ranges": "bytes"}
    if requested:
        headers["Content-Range"] = f"bytes {start}-/*"
    return StreamingResponse(_stream_growing_speech(job, start), status_code=206 if requested else 200,
                             media_type="audio/mpeg", headers=headers)


@app.get("/api/external/sessions")
async def list_external_sessions(request: Request, limit: int = 40) -> list[dict]:
    """Claude/Codex sessions on the box that Home Agent did not start (tmux etc.)."""
    require_token(request)
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{RUNNER_URL.rstrip('/')}/external/sessions", params={"limit": limit})
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


@app.post("/api/external/adopt")
async def adopt_external_session(request: Request) -> dict:
    require_token(request)
    body = await request.json()
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{RUNNER_URL.rstrip('/')}/external/adopt",
            json={"agent": str(body.get("agent") or ""), "thread_id": str(body.get("thread_id") or "")},
        )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code if response.status_code in {404, 409, 422} else 502,
            detail=response.text,
        )
    return enrich_session_info(response.json())


@app.post("/api/sessions/{session_id}/compact")
async def compact_session(request: Request, session_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}/compact")
    if response.status_code >= 400:
        raise HTTPException(status_code=response.status_code if response.status_code == 409 else 502, detail=response.text)
    payload = response.json()
    schedule_session_monitor(str(payload.get("session_id") or ""))
    return payload


@app.post("/api/sessions/{session_id}/stop")
async def stop_session(request: Request, session_id: str) -> dict:
    require_token(request)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{RUNNER_URL.rstrip('/')}/sessions/{session_id}/stop")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=response.text)
    return response.json()


# --- File inbox: phone/browser uploads an agent session can read -------------


def safe_filename(name: str) -> str:
    base = Path(str(name or "").replace("\\", "/")).name.strip()
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    base = re.sub(r"\s+", " ", base)
    if not base:
        base = "upload"
    stem, suffix = os.path.splitext(base)
    return stem[:100] + suffix[:16]


def unique_path(directory: Path, name: str) -> Path:
    candidate = directory / name
    stem, suffix = os.path.splitext(name)
    n = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{n}{suffix}"
        n += 1
    return candidate


def prune_inbox() -> None:
    cutoff = time.time() - INBOX_RETENTION_DAYS * 86400
    try:
        days = list(INBOX_ROOT.iterdir())
    except OSError:
        return
    for day in days:
        if not (day.is_dir() and INBOX_DAY_RE.match(day.name)):
            continue
        try:
            if time.mktime(time.strptime(day.name, "%Y-%m-%d")) < cutoff:
                shutil.rmtree(day)
                LOGGER.info("inbox: pruned %s", day)
        except (OSError, ValueError):
            LOGGER.exception("inbox: prune failed for %s", day)


def inbox_entry(path: Path) -> dict:
    stat = path.stat()
    return {
        "name": path.name,
        "path": str(path),
        "size": stat.st_size,
        "modified": int(stat.st_mtime),
    }


@app.get("/upload", response_class=HTMLResponse)
async def upload_page(request: Request) -> FileResponse:
    return page(request, "upload.html")


@app.post("/api/uploads")
async def upload_files(request: Request, files: list[UploadFile] = File(...)) -> dict:
    require_token(request)
    if not files:
        raise HTTPException(status_code=400, detail="no files")
    prune_inbox()
    day_dir = INBOX_ROOT / time.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for upload in files:
        target = unique_path(day_dir, safe_filename(upload.filename or "upload"))
        size = 0
        try:
            with target.open("xb") as out:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > INBOX_MAX_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"{upload.filename}: over {INBOX_MAX_BYTES // (1024 * 1024)} MB",
                        )
                    out.write(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        LOGGER.info("inbox: saved %s (%d bytes)", target, size)
        saved.append(inbox_entry(target))
    return {"ok": True, "files": saved}


@app.get("/api/uploads")
async def list_uploads(request: Request, days: int = 14) -> dict:
    require_token(request)
    cutoff = time.time() - max(1, min(days, 365)) * 86400
    entries: list[dict] = []
    if INBOX_ROOT.is_dir():
        for day in INBOX_ROOT.iterdir():
            if not (day.is_dir() and INBOX_DAY_RE.match(day.name)):
                continue
            for path in day.iterdir():
                if path.is_file() and path.stat().st_mtime >= cutoff:
                    entries.append(inbox_entry(path))
    entries.sort(key=lambda e: e["modified"], reverse=True)
    return {"root": str(INBOX_ROOT), "files": entries[:200]}


@app.websocket("/ws/sessions/{session_id}")
async def session_ws(websocket: WebSocket, session_id: str) -> None:
    if not gate.allowed(websocket, True):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    runner_ws = RUNNER_URL.replace("http://", "ws://").replace("https://", "wss://")
    runner_ws = f"{runner_ws.rstrip('/')}/sessions/{session_id}/ws"
    async with websockets.connect(runner_ws) as upstream:
        async def browser_to_runner() -> None:
            while True:
                message = await websocket.receive_text()
                await upstream.send(message)

        async def runner_to_browser() -> None:
            async for message in upstream:
                await websocket.send_text(message)

        tasks = {asyncio.create_task(browser_to_runner()), asyncio.create_task(runner_to_browser())}
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        for task in pending:
            task.cancel()
