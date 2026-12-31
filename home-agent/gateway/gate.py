"""Password check for the gateway. State file (written on the host by password.py): scrypt hash plus a mode.
no file = open; watch = open, but reports who already sends the right password; trial = locked for 5 minutes, then open again unless confirmed; on = locked.
The phone app and web pages send the password as ?token= or a Bearer header; a browser that signed in holds a signed cookie instead."""
import hashlib, hmac, json, logging, os, re, time
from pathlib import Path
from urllib.parse import urlparse
FILE = Path(os.environ.get("HOME_AGENT_PASSWORD_FILE", "/home/pi/cecret_lake/home-agent/gateway_password.json"))
COOKIE, DAYS, TRIAL, TRIES, WINDOW = "home_agent_session", 30, 300, 400, 900   # the app sends every keystroke while the password is typed
_state = {"mtime": None, "data": None}; _good: set[str] = set(); _bad: dict[str, dict[str, float]] = {}; _said: dict[tuple, float] = {}


class HideToken(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"([?&]token=)[^&\s\"]*", r"\1hidden", a) if isinstance(a, str) else a for a in record.args)
        return True


for _name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_name).addFilter(HideToken())


def scrypt(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()


def data():
    try:
        mtime = FILE.stat().st_mtime_ns
    except FileNotFoundError:
        _state.update(mtime=None, data=None); return None
    if mtime != _state["mtime"]:
        try:
            value = json.loads(FILE.read_text()); value["hash"], value["salt"], value["mode"]
        except (OSError, ValueError, KeyError, TypeError):
            value = {"mode": "on", "hash": "", "salt": ""}      # damaged file: stay locked
        if (_state["data"] or {}).get("hash") != value["hash"]: _good.clear()
        _state.update(mtime=mtime, data=value)
    return _state["data"]


def locked() -> bool:
    d = data()
    return bool(d) and (d["mode"] == "on" or d["mode"] == "trial" and time.time() < d.get("trial_start", 0) + TRIAL)


def _say(ip: str, what: str) -> None:
    if time.time() - _said.get((ip, what), 0) > 60:
        _said[(ip, what)] = time.time(); print(f"gate: {what} from {ip}", flush=True)


def password_ok(password: str, ip: str) -> bool:
    d = data()
    if not d or not d["hash"] or not password or len(password) > 200: return False
    key = hashlib.sha256((d["salt"] + password).encode()).hexdigest()
    if key in _good: _say(ip, "right password"); return True
    now = time.time(); tried = {k: t for k, t in _bad.get(ip, {}).items() if now - t < WINDOW}; _bad[ip] = tried
    if key in tried or len(tried) >= TRIES: _say(ip, "wrong password"); return False
    if hmac.compare_digest(scrypt(password, d["salt"]), d["hash"]): _good.add(key); _bad.pop(ip, None); _say(ip, "right password"); return True
    if len(_bad) > 500: _bad.clear()
    _bad.setdefault(ip, tried)[key] = now; _say(ip, "wrong password"); return False


def _sign(expires: str) -> str:
    return hmac.new(data()["hash"].encode(), f"{COOKIE}:{expires}".encode(), "sha256").hexdigest()


def new_cookie() -> str:
    expires = str(int(time.time()) + DAYS * 86400); return f"{expires}.{_sign(expires)}"


def cookie_ok(value: str) -> bool:
    d = data(); m = re.fullmatch(r"(\d{1,12})\.([0-9a-f]{64})", value or "")
    return bool(d and d["hash"] and m and int(m[1]) > time.time() and hmac.compare_digest(_sign(m[1]), m[2]))


def same_origin(conn) -> bool:
    origin = conn.headers.get("origin", ""); return bool(origin) and urlparse(origin).netloc == conn.headers.get("host")


def allowed(conn, writes: bool) -> bool:
    """conn is a Request or WebSocket. A cookie alone is not enough to change something: the page must be ours."""
    ip = conn.client.host if conn.client else "?"; auth = conn.headers.get("authorization", "")
    given = conn.query_params.get("token", "") or (auth[7:].strip() if auth.startswith("Bearer ") else "")
    right = password_ok(given, ip) if given else False
    if right or not locked(): return True
    return cookie_ok(conn.cookies.get(COOKIE, "")) and (not writes or same_origin(conn))
