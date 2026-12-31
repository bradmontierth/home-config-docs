#!/usr/bin/env python3
"""Records which smart-home and guest devices open connections to house servers, and on which port, before the beelink is limited to those ports.
Reads the gateway's connection list every 20 s over ssh (read-only; finished connections stay listed for 30-90 s). Runs as user service iot-usage.
  record.py          keep recording into state/usage.db
  record.py report   what was seen"""
import re, sqlite3, subprocess, sys, time
from pathlib import Path
D = Path(__file__).resolve().parent / 'state'; D.mkdir(mode=0o700, exist_ok=True)
M1 = '/home/pi/opnsense-migration/m1sh.sh'
CMD = r"pfctl -ss 2>/dev/null | grep -E '192\.168\.10\.[0-9]+:[0-9]+ .*<- 192\.168\.(20|30|40)\.'; echo END"
ROW = re.compile(r'\S+ (\w+) (192\.168\.10\.\d+):(\d+) .*<- (192\.168\.\d+\.\d+):\d+')
c = sqlite3.connect(D / 'usage.db'); c.execute('create table if not exists use(src text, dst text, proto text, port int, first real, last real, polls int, primary key(src,dst,proto,port))'); c.execute('create table if not exists run(day text primary key, ok int, bad int)')
def poll():
    try: out = subprocess.run([M1], input=CMD, capture_output=True, text=True, timeout=25, env={'M1_HOST': '192.168.10.1', 'PATH': '/usr/bin:/bin', 'HOME': str(Path.home())}).stdout
    except subprocess.TimeoutExpired: out = ''
    ok, now, day = out.rstrip().endswith('END'), time.time(), time.strftime('%F')
    for proto, dst, port, src in {ROW.match(l).groups() for l in out.splitlines() if ROW.match(l)}:
        c.execute('insert into use values(?,?,?,?,?,?,1) on conflict do update set last=excluded.last, polls=polls+1', (src, dst, proto, int(port), now, now))
    c.execute('insert into run values(?,?,?) on conflict do update set ok=ok+excluded.ok, bad=bad+excluded.bad', (day, ok, not ok)); c.commit()
def report():
    n = sqlite3.connect(f"file:{Path(__file__).resolve().parents[2]}/netconsole/state/console.db?mode=ro", uri=True); names = {r[0]: r[1] or r[2] or r[0] for r in n.execute('select ip,descr,host from dev order by seen')}
    for r in c.execute('select * from run'): print('day %s: %d good polls, %d failed' % r)
    nets = {'20': 'Guest', '30': 'NoT', '40': 'IoT'}; f = lambda t: time.strftime('%m-%d %H:%M', time.localtime(t))
    for dst, proto, port, k in c.execute('select dst,proto,port,count(*) from use group by 1,2,3 order by 1,3').fetchall():
        print(f'\n{names.get(dst, dst)} {dst} {proto}/{port}: {k} devices')
        if port not in (53, 123):
            for s, a, b, p in c.execute('select src,first,last,polls from use where dst=? and proto=? and port=? order by src', (dst, proto, port)): print(f'   {nets[s.split(".")[2]]:5} {names.get(s, s):32} {s:15} {f(a)} to {f(b)}, {p} polls')
if sys.argv[1:] == ['report']: report()
else:
    while True: poll(); time.sleep(20)
