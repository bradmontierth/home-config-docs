#!/usr/bin/env python3
"""Home Agent's password (checked by gateway/gate.py; only a scrypt hash is kept, in cecret_lake/home-agent/gateway_password.json).
  page      one-time page on :8821 where Brad picks it. Home Agent stays open ("watch") until locked
  status    mode, and which addresses sent a right or wrong password lately
  trial     lock for 5 minutes, then open again by itself
  confirm   lock for good
  unlock    open again, password kept"""
import json, os, secrets, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent; sys.path[:0] = [str(ROOT / 'gateway'), str(ROOT.parent / 'tools' / 'password-page')]
import gate
def write(d):
    t = gate.FILE.with_suffix('.tmp'); fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(d, f)
    os.replace(t, gate.FILE)
def choose(pw):
    salt = secrets.token_hex(16); old = gate.data() or {}; write(dict(salt=salt, hash=gate.scrypt(pw, salt), mode='on' if old.get('mode') == 'on' else 'watch')); return True
def mode(m, **k): d = gate.data() or sys.exit('no password set yet'); write({**{x: d[x] for x in ('salt', 'hash')}, 'mode': m, **k}); print('mode', m)
if __name__ == '__main__':
    a = sys.argv[1] if len(sys.argv) == 2 else ''
    if a == 'page':
        import page
        page.serve('Home Agent password', 'Choose the password for Home Agent, 16 characters or more: letters, numbers, dashes, dots and underscores. Then type it in the app under Settings, Password.', choose, least=16, simple=True, user='home-agent', done='Saved. Now open the Home Agent app, go to Settings, and type the same password in Password. Then tell Claude.')
    elif a == 'status':
        print('mode', (gate.data() or {}).get('mode', 'no password, open'), '| locked now:', gate.locked())
        for l in subprocess.run(['docker', 'logs', '--since', '30m', '--timestamps', 'home-agent-gateway-1'], capture_output=True, text=True).stdout.splitlines():
            if ' gate: ' in l: print(l[11:19], 'UTC', l.split(' gate: ')[1])
    elif a == 'trial': mode('trial', trial_start=time.time())
    elif a == 'confirm': mode('on')
    elif a == 'unlock': mode('watch')
    else: print(__doc__)
