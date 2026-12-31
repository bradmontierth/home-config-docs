import json, os, re, subprocess, urllib.parse, urllib.request, datetime, pathlib
D = pathlib.Path(__file__).resolve().parent; S = D / 'state'
def sh(cmd, t=60, inp=None):
    try:
        r = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, timeout=t, input=inp)
        return r.returncode, r.stdout.strip()
    except subprocess.TimeoutExpired: return 124, ''
def m1(script, t=50):
    """run an sh script on the live gateway"""
    return sh(['env', 'M1_HOST=192.168.10.1', '/home/pi/opnsense-migration/m1.sh', '/bin/sh', '-s'], t, script)
def log(m):
    with open(S / 'watch.log', 'a') as f: f.write(f"{datetime.datetime.now():%F %T} {m}\n")
    print(m, flush=True)
def push(title, msg, urgent=False):
    if os.environ.get('DRY'): print(f'PUSH[{urgent}] {title} | {msg}'); return True
    env = dict(re.findall(r'^(\w+)=["\']?([^"\'\r\n]*)', open('/home/pi/cecret_lake/pushover/.env').read(), re.M))
    d = dict(token=env['PUSHOVER_API'], user=env['PUSHOVER_USER'], title=title[:200], message=msg[:1000], priority=1 if urgent else 0)
    if env.get('PUSHOVER_DEVICE'): d['device'] = env['PUSHOVER_DEVICE']
    try: urllib.request.urlopen('https://api.pushover.net/1/messages.json', urllib.parse.urlencode(d).encode(), timeout=20); return True
    except Exception as e: log(f'pushover failed: {type(e).__name__}'); return False
def load(n, default=None):
    try: return json.load(open(S / n))
    except Exception: return default
def save(n, o):
    t = S / (n + '.tmp'); t.write_text(json.dumps(o, indent=1)); t.replace(S / n)
