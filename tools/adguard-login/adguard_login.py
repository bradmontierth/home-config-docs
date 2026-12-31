#!/usr/bin/env python3
"""Logins for the AdGuard admin page (http://192.168.10.217:81). AdGuard has no screen for this; it only reads bcrypt hashes from its config.
  adguard_login.py service   make/renew the network console's own login, password in ~/cecret_lake/adguard/console_password
  adguard_login.py page      one-time page on :8821 where Brad picks his password (must be signed in to the console); stops after use or 24 h
Each change restarts AdGuard (a few seconds without DNS) and puts the old config back if lookups or the login fail.
The GX10 replica copies the same config within 15 minutes. CONTAINER, URL and DNS can be overridden for a test copy."""
import base64, os, re, secrets, subprocess, sys, tempfile, time, urllib.error, urllib.request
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
if __name__ == '__main__':
    if sys.argv[1:] == ['service']: service()
    elif sys.argv[1:] == ['page']:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'password-page')); import page
        page.serve('AdGuard password', 'Choose the password for the AdGuard page, 10 characters or more. Your user name there is brad.', lambda pw: set_user('brad', pw), done='Done. AdGuard now asks for brad and this password.', link='http://192.168.10.217:81')
    else: print(__doc__)
