"""Every 5 min: is the gateway and internet healthy? Read-only. Alerts after 2 bad checks in a row, again every 12 h, and once when fixed.
Internet-down alerts cannot leave the house, so they arrive after recovery with the length. TEST='{"temp":95}' overrides readings; STATE=name uses another state file."""
import fcntl, os, sys, time, datetime
from concurrent.futures import ThreadPoolExecutor
from common import *
NAMES = dict(internet='Internet is down', gateway='Gateway does not answer', dns='Name lookups fail (AdGuard on the beelink)', dns_backup='Backup name lookups fail (AdGuard on the GX10)',
    login='Gateway answers, but its health check does not', wireguard='WireGuard on the gateway is not running', dhcp='The address service (DHCP) is not running', casting='The casting helper (mDNS) is not running',
    temp='Gateway is running hot', disk='Gateway disk is filling up', memory='Gateway is low on memory', drive='Gateway drive reports errors', ddns='WireGuard web name points at the wrong address')
def read():
    p = lambda ip: sh(f'ping -c4 -i0.5 -W2 {ip}', 12)[0] == 0
    q = lambda s, n='opnsense.org': sh(f'dig +short +time=3 +tries=2 {n} @{s}', 10)[1].split('\n')[-1]
    M = r'''echo wg=$(wg show wg0 peers 2>/dev/null | wc -l | tr -d ' ') dhcp=$(pgrep dnsmasq | wc -l | tr -d ' ') mdns=$(pgrep mdns-repeater | wc -l | tr -d ' ')
echo temp=$(sysctl -n hw.acpi.thermal.tz0.temperature $(sysctl -aN 2>/dev/null | grep -E '^dev.cpu.[0-9]+.temperature') 2>/dev/null | tr -d C | sort -n | tail -1)
echo disk=$(zpool list -H -o capacity zroot | tr -d %) drive=$(zpool list -H -o health zroot) pending=$(ls /root/update-guard/pending 2>/dev/null | wc -l | tr -d ' ')
echo mem=$(sysctl -n vm.stats.vm.v_free_count vm.stats.vm.v_inactive_count vm.stats.vm.v_page_count | xargs | awk '{printf "%d",($1+$2)*100/$3}') wan=$(ifconfig igc1 | awk '/inet /{print $2;exit}')'''
    with ThreadPoolExecutor() as ex:
        a, b, g, d, d2, w, m = [ex.submit(*x) for x in ((p, '1.1.1.1'), (p, '8.8.8.8'), (p, '192.168.10.1'), (q, '192.168.10.217'), (q, '192.168.10.187'), (q, '1.1.1.1', 'beacheagle.duckdns.org'), (m1, M, 30))]
    r = dict(internet=a.result() or b.result(), gateway=g.result(), dns=bool(d.result()), dns_backup=bool(d2.result()), ddns_ip=w.result())
    if m.result()[0] == 0: r |= {k: v for k, v in (x.split('=', 1) for x in m.result()[1].split() if '=' in x)}
    return r
def judge(r):
    """name -> detail for everything wrong; checks that cannot be judged right now are in skip"""
    bad, skip = {}, set(); n = lambda k: float(r.get(k) or 'nan')
    if not r['gateway']: bad['gateway'] = ''
    if not r['internet']: bad['internet'] = ''; skip |= {'dns', 'dns_backup', 'ddns'}
    else:
        for k in ('dns', 'dns_backup'):
            if not r[k]: bad[k] = ''
        if r.get('wan') and r['ddns_ip'] and r['ddns_ip'] != r['wan']: bad['ddns'] = f"name {r['ddns_ip']}, real {r['wan']}"
    inner = {'wireguard', 'dhcp', 'casting', 'temp', 'disk', 'memory', 'drive'}
    if 'wg' not in r:
        skip |= inner | {'login'} if not r['gateway'] else inner
        if r['gateway']: bad['login'] = ''
    else:
        if n('wg') < 1: bad['wireguard'] = ''
        if n('dhcp') < 1: bad['dhcp'] = ''
        if n('mdns') < 1: bad['casting'] = ''
        if n('temp') >= 85: bad['temp'] = f"{n('temp'):.0f} C"
        if n('disk') >= 80: bad['disk'] = f"{r['disk']}% full"
        if n('mem') < 8: bad['memory'] = f"{r['mem']}% free"
        if r.get('drive') != 'ONLINE': bad['drive'] = str(r.get('drive'))
    return bad, skip
def step(st, bad, skip, now):
    """update state, return (alerts, commit) ; commit runs only once the push was accepted"""
    out, todo = [], []; hm = lambda t: f'{datetime.datetime.fromtimestamp(t):%-I:%M %p}'
    for k in NAMES:
        s = st.get(k)
        if k in bad:
            s = st[k] = s or dict(fails=0, since=now, last=0); s['fails'] += 1; s.pop('fixed', None)
            if s['fails'] >= 2 and now - s['last'] >= 43200:
                out.append(f"{NAMES[k]}{': ' + bad[k] if bad[k] else ''} (since {hm(s['since'])})."); todo.append((k, 'told'))
        elif s and k not in skip:
            if s['fails'] < 2 and not s['last']: del st[k]; continue
            s.setdefault('fixed', now); mins = max(1, round((s['fixed'] - s['since']) / 60))
            out.append(f"Fixed: {NAMES[k][0].lower() + NAMES[k][1:]}. Lasted about {mins} min, from {hm(s['since'])}."); todo.append((k, 'fixed'))
    def commit():
        for k, what in todo:
            if what == 'told': st[k]['last'] = now
            else: del st[k]
    return out, commit
def main():
    lock = open(S / 'gw_watch.lock', 'w')
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: return
    f = os.environ.get('STATE', 'gw_state.json'); r = read() | json.loads(os.environ.get('TEST', '{}')); st = load(f, {})
    if str(r.get('pending', '0')) != '0': return print('update in progress')
    bad, skip = judge(r); out, commit = step(st, bad, skip, time.time())
    if bad: log(f'gw_watch {bad}')
    if out and push('Home gateway' if any(not x.startswith('Fixed') for x in out) else 'Home gateway: fixed', '\n'.join(out), bool(set(bad) & {'gateway', 'internet', 'dhcp', 'drive', 'temp'})): commit()
    save(f, st); save('gw_last.json', dict(time=time.time(), readings=r, bad=bad))
    if os.environ.get('SHOW'): print(json.dumps(dict(readings=r, bad=bad)))
if __name__ == '__main__': main()
