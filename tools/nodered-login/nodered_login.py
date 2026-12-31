#!/usr/bin/env python3
"""Login for the two beelink Node-REDs (:1880 Docker, :1881 systemd). Webhooks are not affected.
  key          make the tools' key (cecret_lake/nodered/auth_header), used as: curl -H @/home/pi/cecret_lake/nodered/auth_header …
  page         one-time page on :8821 where Brad picks the password. A running Node-RED uses it after its next restart
  status       is each one locked, does the key work
  lock 1880    stop, back up, new encryption key for saved logins, turn the login on, start, check; puts everything back if a check fails
  lock 1881    back up and turn the login on in the settings; then Brad runs: sudo systemctl restart nodered
  undo DIR     put back a backup made by lock"""
import hashlib, json, os, re, secrets, shutil, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent; SECRET = Path('/home/pi/cecret_lake/nodered'); HEADER, AUTH, KEY = SECRET / 'auth_header', SECRET / 'admin-auth.json', SECRET / 'credential_key'
DIRS = {'1880': Path(os.environ.get('NR_DIR', '/home/pi/nodered/data')), '1881': Path('/home/pi/.node-red')}; BOX = os.environ.get('NR_BOX', 'node-red-container-main')
LINE = '    adminAuth: require("./admin-auth.js"),\n'; HOOK = '/pushover/device/brad'
def put(p, text, mode=0o600):
    t = p.with_name(p.name + '.new'); t.unlink(missing_ok=True)
    with os.fdopen(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), 'w') as f: f.write(text)
    os.chmod(t, mode); os.replace(t, p)
def node(args, given): return subprocess.run(['docker', 'run', '--rm', '-i', '--network', 'none', '-v', f'{HERE}:/t:ro', '--entrypoint', 'node', 'nodered/node-red:latest-18', *args], input=given, capture_output=True, text=True, check=True, timeout=60).stdout
def make_key():
    SECRET.mkdir(mode=0o700, exist_ok=True)
    if not HEADER.exists(): put(HEADER, 'Authorization: Bearer ' + secrets.token_urlsafe(36) + '\n')
def key(): return HEADER.read_text().split()[-1]
def choose(pw):
    make_key(); h = node(['-e', "process.stdout.write(require('/usr/src/node-red/node_modules/bcryptjs').hashSync(require('fs').readFileSync(0,'utf8'),10))"], pw)
    if not re.fullmatch(r'\$2[aby]\$10\$.{53}', h): return False
    put(AUTH, json.dumps(dict(username='brad', password=h, token_sha256=hashlib.sha256(key().encode()).hexdigest())))
    for d in DIRS.values():
        if (d / 'admin-auth.json').exists(): shutil.copy(AUTH, d / 'admin-auth.json')
    return True
def ask(port, path, auth=False):
    r = urllib.request.Request(f'http://127.0.0.1:{port}{path}', headers={'Authorization': 'Bearer ' + key()} if auth else {})
    try:
        with urllib.request.urlopen(r, timeout=20) as x: return x.status, x.read()
    except urllib.error.HTTPError as e: return e.code, b''
    except OSError: return 0, b''
def install(port):
    d = DIRS[port]; s = (d / 'settings.js').read_text(); assert re.search(r'^module\.exports = \{\n', s, re.M)
    put(d / 'admin-auth.js', (HERE / 'admin-auth.js').read_text(), 0o644); put(d / 'admin-auth.json', AUTH.read_text())
    if LINE not in s: put(d / 'settings.js', s.replace('module.exports = {\n', 'module.exports = {\n' + LINE, 1))
def files(port):
    d = DIRS[port]; f = ['settings.js', '.config.projects.json']
    if port == '1880': f.append('projects/' + json.loads((d / f[1]).read_text())['activeProject'] + '/flows_cred.json')
    return f
def backup(port):
    b = Path(f'/home/pi/backups/nodered-{port}-before-login-{time.strftime("%Y%m%d-%H%M%S")}'); b.mkdir(mode=0o700, parents=True)
    for i, f in enumerate(files(port)): shutil.copy2(DIRS[port] / f, b / str(i))
    put(b / 'where.json', json.dumps(dict(port=port, files=files(port)))); return b
def restore(b):
    w = json.loads((b / 'where.json').read_text())
    for i, f in enumerate(w['files']): t = DIRS[w['port']] / f; put(t, (b / str(i)).read_text(), 0o644)
    return w['port']
def rekey(d):
    old_s = (d / 'settings.js').read_text(); m = re.search(r'^    credentialSecret: *"([^"]+)"', old_s, re.M); c = d / '.config.projects.json'; cfg = json.loads(c.read_text()); p = cfg['projects'][cfg['activeProject']]; f = d / 'projects' / cfg['activeProject'] / 'flows_cred.json'
    new = secrets.token_urlsafe(36); r = json.loads(node(['/t/rekey.js'], json.dumps(dict(old=p['credentialSecret'], new=new, cred=json.loads(f.read_text())))))
    put(KEY, new + '\n'); p['credentialSecret'] = new; put(c, json.dumps(cfg, indent=4), 0o600); put(f, json.dumps(r['cred'], indent=4), 0o644); put(d / 'settings.js', old_s[:m.start(1)] + new + old_s[m.end(1):], 0o600); return r['n']
def docker(*a): return subprocess.run(['docker', *a], capture_output=True, text=True, timeout=90)
def good(count, since):
    bad = ['no answer']
    for _ in range(45):
        time.sleep(2); log = docker('logs', '--since', since, BOX); log = log.stdout + log.stderr
        if 'Started flows' not in log: continue
        n = ask('1880', '/flows', True); bad = [t for t, ok in {'open without a login': ask('1880', '/flows')[0] == 401, 'key or node count wrong': n[0] == 200 and len(json.loads(n[1])) == count, 'editor page': ask('1880', '/')[0] == 200, 'webhook': ask('1880', HOOK)[0] == 200, 'saved logins': not re.search(r'credentials? (could not|cannot)|decrypt|credentials_load_failed', log, re.I)}.items() if not ok]
        if not bad: break
    return bad
def lock_main():
    s, body = ask('1880', '/flows', True); assert s == 200 and ask('1880', HOOK)[0] == 200, 'not healthy before the change, stopped'
    count = len(json.loads(body)); t0 = time.time(); docker('stop', '-t', '30', BOX); b = backup('1880')
    try: n = rekey(DIRS['1880']); install('1880'); since = str(int(time.time())); docker('start', BOX); bad = good(count, since)
    except Exception as e: bad = [type(e).__name__ + ' ' + str(e)[:80]]
    if not bad: return print(f'locked. {count} nodes, {n} saved logins, {time.time() - t0:.0f} s in all. Undo: {Path(__file__).name} undo {b}')
    print('FAILED:', ', '.join(bad), '- putting the old settings back'); docker('stop', '-t', '30', BOX); restore(b); docker('start', BOX); time.sleep(20); print('open again:', ask('1880', '/flows')[0] == 200)
if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['key']: make_key(); print('key file', HEADER)
    elif a == ['page']:
        make_key(); sys.path.insert(0, str(HERE.parent / 'password-page')); import page
        page.serve('Node-RED password', 'Choose the password for both Node-RED editors, 12 characters or more. The username is brad. It starts working at the next restart, which Claude will plan with you.', choose, least=12, done='Saved. Now tell Claude.')
    elif a == ['status']:
        print('password chosen:', AUTH.exists())
        for p in DIRS: x = ask(p, '/flows')[0]; print(p, {200: 'OPEN', 401: 'locked'}.get(x, f'answer {x}'), '| key works:', ask(p, '/flows', True)[0] == 200, '| login in settings:', LINE in (DIRS[p] / 'settings.js').read_text())
    elif a[:1] == ['lock'] and a[1:] in (['1880'], ['1881']):
        AUTH.exists() or sys.exit('no password chosen yet')
        if a[1] == '1880': lock_main()
        else: print('backup', backup('1881')); install('1881'); print('now: sudo systemctl restart nodered')
    elif a[:1] == ['undo'] and len(a) == 2:
        p = json.loads((Path(a[1]) / 'where.json').read_text())['port']
        if p == '1880': docker('stop', '-t', '30', BOX); restore(Path(a[1])); docker('start', BOX); print('old settings back, started')
        else: restore(Path(a[1])); print('old settings back. now: sudo systemctl restart nodered')
    else: print(__doc__)
