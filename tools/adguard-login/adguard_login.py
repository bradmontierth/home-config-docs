#!/usr/bin/env python3
"""Logins for the AdGuard admin page (http://192.168.10.217:81). AdGuard has no screen for this; it only reads bcrypt hashes from its config.
  adguard_login.py service   make/renew the network console's own login, password in ~/cecret_lake/adguard/console_password
  adguard_login.py page      one-time page on :8821 where Brad picks his password (must be signed in to the console); stops after use or 24 h
Each change restarts AdGuard (a few seconds without DNS) and puts the old config back if lookups or the login fail.
The GX10 replica copies the same config within 15 minutes. CONTAINER, URL and DNS can be overridden for a test copy."""
import base64, json, os, re, secrets, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import bcrypt
NC = Path(__file__).resolve().parents[2] / 'netconsole'; sys.path.insert(0, str(NC))
import auth
BOX, URL, DNS = os.environ.get('CONTAINER', 'adguardhome'), os.environ.get('URL', 'http://127.0.0.1:81'), os.environ.get('DNS', '127.0.0.1')
CONF, SECRET = '/opt/adguardhome/conf/AdGuardHome.yaml', Path(os.environ.get('SECRET', '/home/pi/cecret_lake/adguard/console_password'))
def run(*a): return subprocess.run(a, check=True, capture_output=True, timeout=60).stdout
def status(user=None, pw=''):
    r = urllib.request.Request(URL + '/control/status', headers={'Authorization': 'Basic ' + base64.b64encode(f'{user}:{pw}'.encode()).decode()} if user else {})
    try: return urllib.request.urlopen(r, timeout=5).status
    except urllib.error.HTTPError as e: return e.code
    except OSError: return 0
def lookup(): return subprocess.run(['dig', '+short', '+time=2', '+tries=1', '@' + DNS, 'example.com'], capture_output=True, text=True).stdout.strip()[:1].isdigit()
def put(text):
    with tempfile.NamedTemporaryFile(dir=auth.STATE) as f:      # private directory, mode 600
        f.write(text); f.flush(); run('docker', 'cp', f.name, f'{BOX}:{CONF}')
    run('docker', 'exec', BOX, 'chown', 'root:root', CONF); run('docker', 'exec', BOX, 'chmod', '600', CONF); run('docker', 'restart', '-t', '5', BOX)
def works(user, pw):
    end = time.time() + 20
    while time.time() < end:
        if status(user, pw) == 200 and lookup(): return status() in (401, 403)
        time.sleep(1)
    return False
def set_user(user, pw):
    old = run('docker', 'exec', BOX, 'cat', CONF); m = re.search(rb'^users:(?: \[\]\n|\n(?:[ -].*\n)*)', old, re.M)
    if not m or b'\ndns:' not in old: raise SystemExit('config not understood, nothing changed')
    have = dict(re.findall(r'- name: (\S+)\s+password: (\S+)', m[0].decode())); have[user] = bcrypt.hashpw(pw.encode(), bcrypt.gensalt(10)).decode()
    block = 'users:\n' + ''.join(f'  - name: {u}\n    password: {h}\n' for u, h in have.items())
    put(old[:m.start()] + block.encode() + old[m.end():])
    if works(user, pw): return True
    put(old); return False
def service():
    pw = secrets.token_urlsafe(32); SECRET.parent.mkdir(mode=0o700, exist_ok=True)
    if not set_user('console', pw): raise SystemExit('FAILED, old config restored')
    fd = os.open(SECRET, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, pw.encode()); os.close(fd); print('ok, saved to', SECRET)
HEAD = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><title>AdGuard password</title><link rel="stylesheet" href="style.css"></head><body class="gate"><main><h1>AdGuard password</h1>'
OUT = HEAD + '<p class="dim">Sign in to the network console first, then reload this page.</p><p style="margin-top:14px"><a href="http://192.168.10.217:8820/">Open the console</a></p></main></body></html>'
FORM = HEAD + '''<p class="dim">Choose the password for the AdGuard page, 10 characters or more. Your user name there is <b>brad</b>.</p><form id="f"><input class="sr" name="username" autocomplete="username" value="brad" tabindex="-1" aria-hidden="true" readonly>
<label for="pw">Password</label><input id="pw" type="password" autocomplete="new-password" required><label for="again">Password again</label><input id="again" type="password" autocomplete="new-password" required><p id="err" role="alert"></p><button>Set password</button></form></main><script src="page.js"></script></body></html>'''
JS = '''const $=s=>document.querySelector(s),err=t=>{$('#err').textContent=t},b=$('#f button');$('#pw').focus();
$('#f').onsubmit=async e=>{e.preventDefault();err('');const password=$('#pw').value;if(password.length<10)return err('Use at least 10 characters.');if(new TextEncoder().encode(password).length>72)return err('That is too long. Use 72 characters or fewer.');if(password!==$('#again').value)return err('The two passwords do not match.');
b.disabled=true;b.textContent='Setting it, about 10 seconds';try{const r=await fetch('set',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password})}),j=await r.json();if(r.ok){const p=document.createElement('p'),a=document.createElement('a');p.textContent='Done. AdGuard now asks for brad and this password. ';a.href='http://192.168.10.217:81';a.textContent='Open AdGuard';p.append(a);$('#f').replaceWith(p);return}err(j.error)}catch{err('No answer. Try again.')}b.disabled=false;b.textContent='Set password'};'''
ONE = threading.Lock()
class H(BaseHTTPRequestHandler):
    timeout = 20; server_version = 'setup'; sys_version = ''
    def log_message(s, *a): pass
    def send(s, code, body, kind):
        s.send_response(code)
        for k, v in {'Content-Type': kind, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'"}.items(): s.send_header(k, v)
        s.end_headers(); s.wfile.write(body)
    def ok(s):
        m = re.search(r'(?:^|;\s*)netconsole=([\w-]+)', s.headers.get('Cookie', ''))
        return re.match(r'192\.168\.(10|3)\.\d+$', s.client_address[0]) and re.fullmatch(r'192\.168\.10\.217:\d+', s.headers.get('Host', '')) and auth.valid(m and m[1])
    def do_GET(s):
        f = {'/style.css': ('style.css', 'text/css'), '/archivo.woff2': ('archivo.woff2', 'font/woff2')}.get(s.path)
        if f: return s.send(200, (NC / 'www' / f[0]).read_bytes(), f[1])
        if s.path == '/page.js': return s.send(200, JS.encode(), 'text/javascript')
        s.send(200, (FORM if s.ok() else OUT).encode(), 'text/html; charset=utf-8')
    def do_POST(s):
        say = lambda c, **k: s.send(c, json.dumps(k).encode(), 'application/json')
        if s.path != '/set' or not s.ok() or s.headers.get('Origin') != 'http://' + s.headers['Host']: return say(403, error='Sign in to the network console first.')
        try: pw = json.loads(s.rfile.read(min(int(s.headers.get('Content-Length', 0)), 4096)))['password']; assert isinstance(pw, str) and len(pw) >= 10 and len(pw.encode()) <= 72
        except Exception: return say(400, error='Use 10 to 72 characters.')
        try:
            with ONE: good = set_user('brad', pw)
        except Exception as e: print('error', type(e).__name__, flush=True); good = False
        print('password set' if good else 'failed, old config kept', flush=True)
        if not good: return say(500, error='That did not work. The old settings are back.')
        say(200); threading.Thread(target=s.server.shutdown).start()
if __name__ == '__main__':
    if sys.argv[1:] == ['service']: service()
    elif sys.argv[1:] == ['page']:
        srv = ThreadingHTTPServer(('192.168.10.217', int(os.environ.get('PORT', '8821'))), H); t = threading.Timer(86400, srv.shutdown); t.daemon = True; t.start(); srv.serve_forever()
    else: print(__doc__)
