#!/usr/bin/env python3
"""Nightly backup jobs on the beelink (moved here from Node-RED :1881, 2026-12-31). Every job alerts Brad's phone when it fails.
  list          jobs, times, last result
  run NAME      run one now
  check         alert if any job has no good run in the last 26 h (runs daily at 08:00)
  install       write and start the systemd user timers (hostjob-NAME.timer)
Logs: journalctl --user -u hostjob-NAME"""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
HERE = Path(__file__).resolve().parent; STATE = HERE / 'state'; S = '/home/pi/scripts/'; B = '/home/pi/backups/'; UNITS = Path.home() / '.config/systemd/user'
# name: (time, command or function name, seconds allowed, file that must be new (%a = weekday), smallest believable MB, exit codes that already alerted)
JOBS = {
    'joplin':        ('03:01', [S + 'backup_joplin.sh'], 900, B + 'joplin_db_backup_%a.sql', 5, ()),
    'paperless':     ('03:03', [S + 'export_paperless.sh'], 2400, B + 'paperless_backup_%a.tar.gz.gpg', 50, ()),
    'media-center':  ('03:40', [S + 'media_center_backup.sh'], 300, B + 'media-center/daily/media-center-%Y%m%d.db.gz', 0.1, ()),
    'hubitat':       ('03:50', 'hubitat', 180, '/home/pi/hubbackups/hubitat/Home(new)%a', 0.5, ()),
    'homeassistant': ('03:54', [S + 'ha_backup.sh'], 900, B + 'homeassistant_%a.tar', 500, ()),
    'grafana':       ('03:55', 'grafana', 300, '/home/pi/grafana/grafana_backup.sql', 1, ()),
    'homelab':       ('04:05', [S + 'homelab_config_backup.sh', '--upload-s3'], 7200, None, 0, (3,)),
    'immich':        ('04:30', [S + 'immich_backup.sh', 'backup'], 21600, None, 0, ()),
}
def hubitat(out, limit):
    with urllib.request.urlopen('http://192.168.10.77/hub/backupDB?fileName=latest', timeout=limit) as r: data, name = r.read(), r.headers.get('Content-Disposition', '')
    if '.lzf' not in name: raise RuntimeError('the hub did not send a backup file')
    save(out, data); print(name)
def grafana(out, limit):
    r = subprocess.run(['docker', 'exec', 'grafana-grafana_db-1', 'sh', '-c', 'exec mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" grafana'], capture_output=True, timeout=limit)
    if r.returncode or b'Dump completed' not in r.stdout[-200:]: raise RuntimeError('mysqldump failed: ' + r.stderr.decode()[-200:])
    save(out, r.stdout)
def save(out, data): t = out.with_name(out.name + '.new'); t.write_bytes(data); os.replace(t, out)
def alert(title, text):
    env = dict(re.findall(r'^(PUSHOVER_\w+)=["\']?([^"\'\r\n]*)', Path('/home/pi/cecret_lake/pushover/.env').read_text(), re.M)); d = dict(token=env['PUSHOVER_API'], user=env['PUSHOVER_USER'], title=title, message=text)
    try: # phone name comes from the main Node-RED; without it the alert goes to all of Brad's devices
        with urllib.request.urlopen('http://127.0.0.1:1880/pushover/device/brad', timeout=5) as r: v = r.read().decode().strip(); v = json.loads(v) if v[:1] in '{"' else v; d['device'] = v['device'] if isinstance(v, dict) else v
    except Exception: pass
    for wait in (0, 30, 120):
        time.sleep(wait)
        try: return urllib.request.urlopen('https://api.pushover.net/1/messages.json', urllib.parse.urlencode(d).encode(), timeout=20).status
        except Exception as e: print('alert not sent:', type(e).__name__, flush=True)
def last(n):
    try: return json.loads((STATE / f'{n}.json').read_text())
    except Exception: return {}
def run(n):
    at, cmd, limit, out, mb, told = JOBS[n]; t0 = time.time(); err, rc = '', 0; out = out and Path(datetime.now().strftime(out))
    try:
        if isinstance(cmd, str): globals()[cmd](out, limit)
        else:
            r = subprocess.run(cmd, cwd='/home/pi/scripts', stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', timeout=limit); rc = r.returncode; print(r.stdout[-4000:], flush=True)
            if rc: err = f'exit code {rc}. ' + r.stdout.strip()[-300:]
        if not err and out: # some of the scripts end with 0 even when the dump failed; Home Assistant's own backup file is an hour or so older than the job
            st = out.stat() if out.exists() else None
            if not st or st.st_mtime < t0 - 7200: err = f'no new file at {out}'
            elif st.st_size < mb * 1e6: err = f'{out.name} is only {st.st_size / 1e6:.1f} MB'
    except subprocess.TimeoutExpired: err = f'stopped after {limit // 60} min'
    except Exception as e: err = f'{type(e).__name__}: {str(e)[:300]}'
    STATE.mkdir(exist_ok=True); s = last(n); s.update(ok=not err, ended=time.time(), seconds=round(time.time() - t0), error=err)
    if not err: s['good'] = time.time()
    (STATE / f'{n}.json').write_text(json.dumps(s)); print(n, 'ok' if not err else 'FAILED ' + err, f'{s["seconds"]} s', flush=True)
    if err and rc not in told: alert(f'Backup failed: {n}', err)
    return not err
def check():
    old = [n for n in JOBS if time.time() - last(n).get('good', 0) > 26 * 3600]; print('late:', old)
    if old: alert('Backups are late', 'No good run in the last 26 hours: ' + ', '.join(old))
def install():
    UNITS.mkdir(parents=True, exist_ok=True); T = {**{n: (j[0], 'run ' + n) for n, j in JOBS.items()}, 'check': ('08:00', 'check')}
    for n, (at, args) in T.items():
        (UNITS / f'hostjob-{n}.service').write_text(f'[Unit]\nDescription=Nightly job: {n}\n[Service]\nType=oneshot\nEnvironment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/snap/bin\nExecStart=/usr/bin/python3 -u {HERE}/jobs.py {args}\n')
        (UNITS / f'hostjob-{n}.timer').write_text(f'[Unit]\nDescription=Nightly job: {n}\n[Timer]\nOnCalendar=*-*-* {at}:00\nPersistent=true\nAccuracySec=1s\n[Install]\nWantedBy=timers.target\n')
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True); subprocess.run(['systemctl', '--user', 'enable', '--now', *[f'hostjob-{n}.timer' for n in T]], check=True)
if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['list']:
        for n, j in JOBS.items(): s = last(n); print(f"{n:14}{j[0]}  {'never ran' if not s else ('ok' if s['ok'] else 'FAILED') + datetime.fromtimestamp(s['ended']).strftime(' %a %H:%M') + f' {s["seconds"]} s ' + s['error'][:100]}")
    elif a[:1] == ['run'] and len(a) == 2 and a[1] in JOBS: sys.exit(not run(a[1]))
    elif a == ['check']: check()
    elif a == ['install']: install()
    else: print(__doc__)
