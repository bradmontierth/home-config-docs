"""Every minute: read the gateway, ping known devices, update state/console.db. Changes nothing anywhere else. ONCE=1 runs a single pass."""
import os, re, socket, subprocess, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
from common import *
M1 = '/home/pi/opnsense-migration/m1.sh'; ENV = os.environ | {'M1_HOST': '192.168.10.1'}
AWAY = 600        # not heard from for this long = offline
ROAMS = re.compile(r'phone|ipad|pixel|watch|laptop|air\b|macbook|book|bradilluminate|nauss', re.I)
def oui():
    d = {}
    try:
        for l in open('/usr/share/ieee-data/oui.txt', errors='replace'):
            m = re.match(r'([0-9A-F]{2})-([0-9A-F]{2})-([0-9A-F]{2})\s+\(hex\)\s+(.*)', l)
            if m: d[f'{m[1]}:{m[2]}:{m[3]}'.lower()] = m[4].strip()
    except OSError: pass
    return d
OUI = oui()
def vendor(mac): return 'Private address' if int(mac[1], 16) & 2 else OUI.get(mac[:8], '').replace('IEEE Registration Authority', '')
def gateway(off):
    src = f'OFF = {off!r}\n' + (HERE / 'gateway_read.py').read_text()
    r = subprocess.run([M1, '/usr/local/bin/python3 -I -'], input=src, capture_output=True, text=True, timeout=100, env=ENV)
    if r.returncode: raise RuntimeError('gateway read failed: ' + r.stderr[-300:])
    return json.loads(r.stdout)
def ping(ip):
    r = subprocess.run(['ping', '-n', '-c2', '-i0.3', '-W1', ip], capture_output=True, text=True)
    m = re.search(r'= [\d.]+/([\d.]+)', r.stdout); return ip, (float(m[1]) if m else None)
def ptr(ip):
    try: return ip, socket.gethostbyaddr(ip)[0]
    except OSError: return ip, ''
def once(c):
    now = time.time(); kv = lambda k, d=None: (lambda r: json.loads(r[0]) if r else d)(c.execute('select v from kv where k=?', (k,)).fetchone())
    put = lambda k, v: c.execute('insert or replace into kv values(?,?)', (k, json.dumps(v)))
    g = gateway(kv('offsets', {})); first = not c.execute('select 1 from dev limit 1').fetchone()
    ev = lambda kind, mac, text, major: None if first else c.execute('insert into ev(t,kind,mac,text,major) values(?,?,?,?,?)', (now, kind, mac, text, major))
    c.executemany('insert into blk values(?,?,?,?,?,?,?,?,?,?,?) on conflict do update set n=n+excluded.n, last=max(last,excluded.last), first=min(first,excluded.first)', g['blocks'])
    put('offsets', g['offsets']); put('rules', g['rules'])
    # who is where: live table first, then leases, then reservations
    info = {}
    for mac, ip, host, descr in g['names']:
        if mac: info.setdefault(mac, dict(ip=ip, host=host, descr=descr))
    for exp, mac, ip, host in g['leases']:
        if re.fullmatch(r'[0-9a-f:]{17}', mac):
            d = info.setdefault(mac, dict(ip=ip, host='', descr='')); d['ip'] = ip; d['host'] = d['host'] or host.strip('*')
    arp = {}
    for ip, mac, ifc, left in g['arp']:
        if not ip.startswith('192.168.') or ifc == 'igc1': continue
        if left > arp.get(mac, (0, 0))[1]: arp[mac] = (ip, left)
    # the gateway forgets main-network devices that never talk through it, so add what this machine knows
    held = {ip for ip, _ in arp.values()}
    for m in re.finditer(r'^(192\.168\.10\.\d+) dev \S+ lladdr ([0-9a-f:]{17}) (?:REACHABLE|STALE|DELAY|PROBE)', subprocess.run(['ip', '-4', 'neigh'], capture_output=True, text=True).stdout, re.M):
        if m[1] not in held and m[2] not in arp: arp[m[2]] = (m[1], 0)
    for mac, (ip, left) in arp.items(): info.setdefault(mac, dict(host='', descr=''))['ip'] = ip
    # a reservation for a device's other network port: the name belongs to whoever really holds the address
    holder = {ip: mac for mac, (ip, left) in arp.items()}; alias = load(HERE / 'names.json') or {}
    for mac in [m for m, d in info.items() if m not in arp and holder.get(d['ip'], m) != m]:
        d = info.pop(mac); h = info[holder[d['ip']]]
        if not h['host'] and not h['descr']: h |= dict(host=d['host'], descr=d['descr'])
        c.execute('delete from dev where mac=? and seen=0', (mac,))
    for d in info.values(): d['descr'] = alias.get(d['ip'], d['descr'])
    ips = sorted({d['ip'] for d in info.values() if d['ip'].startswith('192.168.')})
    with ThreadPoolExecutor(40) as ex: up = dict(ex.map(ping, ips + ['1.1.1.1']))
    per = {}
    for s, d, p, pr in g['conns']: per[s] = per.get(s, 0) + 1
    seen = {}
    for mac, d in info.items():
        if up.get(d['ip']) is not None and (mac in arp or d['ip'] == '192.168.10.217'): seen[mac] = now
        elif mac in arp and arp[mac][1] > 1200 - 180: seen[mac] = now
    for ep, allowed, hs, rx, tx in g['wg']:
        ip = allowed.split('/')[0]; mac = 'vpn:' + ip
        info[mac] = dict(ip=ip, host=g['wgnames'].get(ip, ip), descr=alias.get(ip, '')); 
        if int(hs): seen[mac] = int(hs)
    put('wg', [[a.split('/')[0], ep, int(hs), int(rx), int(tx)] for ep, a, hs, rx, tx in g['wg']])
    base = set((load(HERE / 'state' / 'always_on.json') or []))
    old = {r['mac']: r for r in c.execute('select * from dev')}
    for mac, d in info.items():
        o = old.get(mac); s = seen.get(mac, o['seen'] if o else 0) or 0; on = int(now - s < AWAY); vpn = mac.startswith('vpn:')
        label = d['descr'] or d['host'] or d['ip']; obs = (o['obs'] if o else 0) + 1; hits = (o['hits'] if o else 0) + (seen.get(mac, 0) > now - 90)
        steady = o['steady'] if o else int(d['ip'] in base and not ROAMS.search(label))
        if not vpn and not steady and obs > 1440 and hits / obs > .98 and not ROAMS.search(label): steady = 1
        if steady and s and now - s > 7 * 86400: steady = 0
        if obs > 2880: obs //= 2; hits //= 2
        since = o['since'] if o and o['online'] == on else (now if o else s)
        if not o:
            if on and not vpn: ev('new', mac, f"New device on {net(d['ip'])}: {d['host'] or vendor(mac) or mac}", 1)
        elif o['online'] != on:
            gone = f"{(now - o['since']) / 60:.0f}"
            ev('up' if on else 'down', mac, f'{label} is back' if on else f'{label} stopped answering', int(steady and not vpn))
        c.execute('insert into dev values(?,?,?,?,?,?,?,?,?,?,?,?,?) on conflict do update set ip=excluded.ip,host=excluded.host,descr=excluded.descr,seen=excluded.seen,online=excluded.online,since=excluded.since,steady=excluded.steady,vendor=excluded.vendor,obs=excluded.obs,hits=excluded.hits,conns=excluded.conns',
                  (mac, d['ip'], d['host'], d['descr'], '' if vpn else vendor(mac), now, s, on, since, steady, obs, hits, per.get(d['ip'], 0)))
    c.execute('delete from conn'); agg = {}
    for x in g['conns']: agg[tuple(x)] = agg.get(tuple(x), 0) + 1
    c.executemany('insert into conn values(?,?,?,?,?)', [k + (n,) for k, n in agg.items()])
    last = kv('counters'); w = g['wan']
    if last and w['rx'] >= last['rx'] and w['tx'] >= last['tx'] and 5 < g['time'] - last['t'] < 400:
        dt = g['time'] - last['t']; c.execute('insert or replace into sample values(?,?,?,?,?)', (int(now), (w['rx'] - last['rx']) * 8 / dt / 1e6, (w['tx'] - last['tx']) * 8 / dt / 1e6, up['1.1.1.1'], g['load']))
    put('counters', dict(t=g['time'], rx=w['rx'], tx=w['tx']))
    put('gw', {k: g.get(k) for k in ('boot', 'load', 'cpus', 'version', 'wan_ip', 'lan', 'wan')} | dict(time=now, ping=up['1.1.1.1'], online=up.get('1.1.1.1') is not None))
    # problems found by the 5-minute health check become timeline entries
    bad = sorted((load(SEC / 'gw_last.json') or {}).get('bad') or {}); was = kv('bad', [])
    for b in set(bad) - set(was): ev('bad', '', f'Gateway check: {b} problem', 1)
    for b in set(was) - set(bad): ev('ok', '', f'Gateway check: {b} is fine again', 1)
    put('bad', bad)
    # friendly names for our own Tailscale peers, so they are not mistaken for strangers
    try:
        t = json.loads(subprocess.run(['tailscale', 'status', '--json'], capture_output=True, text=True, timeout=15).stdout); known = kv('peers', {})
        for p in t.get('Peer', {}).values():
            if p.get('CurAddr'): known[p['CurAddr'].rsplit(':', 1)[0]] = p['HostName']
        put('peers', known)
    except (ValueError, OSError, subprocess.SubprocessError): pass
    want = [r[0] for r in c.execute("select ip from (select case when iface='igc1' then src else dst end ip, sum(n) s from blk where hour>=? group by 1) where ip not like '192.168.%' and ip not in (select ip from rdns where t>?) order by s desc limit 40", (time.strftime('%Y-%m-%dT%H', time.localtime(now - 86400)), now - 7 * 86400))]
    with ThreadPoolExecutor(20) as ex: c.executemany('insert or replace into rdns values(?,?,?)', [(*x, now) for x in ex.map(ptr, want)])
    c.execute('delete from blk where hour<?', (time.strftime('%Y-%m-%dT%H', time.localtime(now - 14 * 86400)),)); c.execute('delete from sample where t<?', (now - 8 * 86400,)); c.execute('delete from ev where t<?', (now - 60 * 86400,))
    put('error', None); c.commit()
def main():
    c = db(); os.chmod(DB, 0o600); print('collector started', flush=True); failing = False
    while True:
        t = time.time()
        try:
            once(c)
            if failing: print('recovered', flush=True)
            failing = False
        except Exception as e:
            c.rollback(); c.execute('insert or replace into kv values(?,?)', ('error', json.dumps([time.time(), str(e)[:200]]))); c.commit()
            if not failing: traceback.print_exc()
            failing = True
            if os.environ.get('ONCE'): sys.exit(1)
        if os.environ.get('ONCE'): return print(f'one pass took {time.time() - t:.1f}s')
        time.sleep(max(5, 60 - (time.time() - t)))
if __name__ == '__main__': main()
