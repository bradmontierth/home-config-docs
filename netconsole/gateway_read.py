"""Runs ON the gateway, piped over ssh by collector.py (nothing is installed there). Read-only.
OFF = {filter log name: byte offset already counted}. Prints one JSON object. Never prints keys or passwords."""
import glob, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
def sh(c): return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=25).stdout
out = dict(time=time.time())
# blocked traffic, only the part of the log not read before
agg, offs, budget = {}, {}, 400_000_000
for f in sorted(glob.glob('/var/log/filter/filter_*.log'))[-3:]:
    name = os.path.basename(f); size = os.path.getsize(f)
    pos = OFF.get(name, size if OFF and name < max(OFF) else 0)
    if pos > size: pos = 0
    with open(f, 'rb') as h:
        h.seek(pos)
        while budget > 0:
            line = h.readline()
            if not line.endswith(b'\n'): break
            pos += len(line); budget -= len(line)
            if b',block,' not in line: continue
            try:
                head, _, body = line.decode('ascii', 'replace').partition('] ')
                p = body.strip().split(','); ts = head.split(' ')[1][:19]
                if p[6] != 'block' or p[8] != '4': continue
                proto = p[16]; port = p[21] if proto in ('tcp', 'udp') else ''
                late = int(proto == 'tcp' and p[23] != 'S')
            except IndexError: continue
            k = (ts[:13], p[4], p[3], proto, p[18], p[19], port, late)
            a = agg.get(k)
            if a: a[0] += 1; a[2] = ts
            else: agg[k] = [1, ts, ts]
    offs[name] = pos
out['blocks'] = [list(k) + v for k, v in agg.items()]; out['offsets'] = offs
out['rules'] = {}
try:
    for l in open('/tmp/rules.debug'):
        m = re.search(r'label "([^"]+)" # (.*)', l)
        if m: out['rules'][m[1]] = m[2].strip()
except OSError: pass
out['arp'] = [[m[1], m[2], m[3], int(m[4])] for m in re.finditer(r'\(([\d.]+)\) at ([0-9a-f:]{17}) on (\S+) expires in (\d+)', sh('arp -an'))]
out['leases'] = [l.split()[:4] for l in open('/var/db/dnsmasq.leases') if len(l.split()) >= 4]
r = ET.parse('/conf/config.xml').getroot(); g = lambda e, t: (e.findtext(t) or '').strip()
out['names'] = [[g(h, 'hwaddr').lower(), g(h, 'ip'), g(h, 'host'), g(h, 'descr')] for d in r.iter('dnsmasq') for h in d.findall('hosts')]
out['wgnames'] = {g(c, 'tunneladdress').split('/')[0]: g(c, 'name') for c in r.iter('client') if g(c, 'tunneladdress')}
# wg "dump" columns: public, preshared, endpoint, allowed, handshake, rx, tx ; the two keys are dropped here
out['wg'] = [l.split('\t')[2:7] for l in sh('wg show wg0 dump').splitlines()[1:]]
conns = []
for l in sh('pfctl -ss').splitlines():
    m = re.match(r'\S+ (\w+) ([\d.]+)(?::(\d+))? <- (192\.168\.[\d.]+)(?::\d+)?\s+(\S+)', l)
    if m and 'ESTABLISHED:ESTABLISHED' in (m[5],) or m and m[5] == 'MULTIPLE:MULTIPLE': conns.append([m[4], m[2], m[3] or '', m[1]])
out['conns'] = conns
for n, i in (('wan', 'igc1'), ('lan', 'igc0')):
    for l in sh(f'netstat -I {i} -bn').splitlines():
        c = l.split()
        if len(c) > 10 and c[2].startswith('<Link'): out[n] = dict(rx=int(c[7]), tx=int(c[10]), errs=int(c[5]) + int(c[9]))
        elif len(c) > 3 and re.match(r'[\d.]+$', c[3]) and n == 'wan': out['wan_ip'] = c[3]
s = dict(l.split(': ', 1) for l in sh('sysctl kern.boottime vm.loadavg hw.ncpu').splitlines() if ': ' in l)
out['boot'] = int(re.search(r'sec = (\d+)', s['kern.boottime'])[1]); out['load'] = float(s['vm.loadavg'].split()[1]); out['cpus'] = int(s['hw.ncpu'])
out['version'] = sh('opnsense-version').strip()
print(json.dumps(out))
