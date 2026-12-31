"""Sign-in for the console. One house password, kept only as a scrypt hash in state/auth.json.
  python3 auth.py reset     forget the password, sign everyone out, print a one-time setup code (24 h)
  python3 auth.py session   print a 10-minute session token, for screenshots and tests"""
import hashlib, hmac, os, secrets, sys, threading
from common import *
AUTH, SESS, DAYS, LOCK = STATE / 'auth.json', STATE / 'sessions.json', 30, threading.RLock()
FAILS = {}      # address -> times of recent wrong tries
def save(p, d):
    t = p.with_suffix(f'.{os.getpid()}.tmp'); fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(d, f)
    os.replace(t, p)
def h(token): return hashlib.sha256(token.encode()).hexdigest()
def scrypt(pw, salt): return hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()
def clean(code): return re.sub(r'[^A-Z0-9]', '', code.upper())
def is_set(): return bool((load(AUTH) or {}).get('hash'))
def new_session(secs):
    with LOCK:
        now = time.time(); d = {k: v for k, v in (load(SESS) or {}).items() if v > now}; t = secrets.token_urlsafe(32); d[h(t)] = now + secs; save(SESS, d); return t
def valid(token): return bool(token) and (load(SESS) or {}).get(h(token), 0) > time.time()
def end(token):
    with LOCK: d = load(SESS) or {}; d.pop(h(token), None); save(SESS, d)
def attempt(ip, check):
    """Runs check() unless this address, or everyone together, has guessed wrong too often in 15 minutes. One at a time, so guesses cannot run in parallel."""
    with LOCK:
        now = time.time()
        for k in list(FAILS):
            FAILS[k] = [t for t in FAILS[k] if now - t < 900]
            if not FAILS[k]: del FAILS[k]
        if len(FAILS.get(ip, [])) >= 8 or sum(map(len, FAILS.values())) >= 40: return None
        if check(): FAILS.pop(ip, None); return True
        FAILS.setdefault(ip, []).append(now); return False
def login(pw):
    a = load(AUTH) or {}; return bool(a.get('hash')) and hmac.compare_digest(scrypt(pw, a['salt']), a['hash'])
def setup(code, pw):
    a = load(AUTH) or {}
    if a.get('hash') or a.get('until', 0) < time.time() or not hmac.compare_digest(h(clean(code)), a.get('code', '')): return False
    salt = secrets.token_hex(16); save(AUTH, dict(salt=salt, hash=scrypt(pw, salt), set=time.time())); save(SESS, {}); return True
if __name__ == '__main__':
    if sys.argv[1:] == ['reset']:
        c = ''.join(secrets.choice('ABCDEFGHJKMNPQRSTUVWXYZ23456789') for _ in range(10)); save(AUTH, dict(code=h(c), until=time.time() + 86400)); save(SESS, {}); print(f'{c[:5]}-{c[5:]}')
    elif sys.argv[1:] == ['session']: print(new_session(600))
    else: print(__doc__)
