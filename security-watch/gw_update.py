"""Install offered small OPNsense updates (never a new major release), check the house, confirm. Unconfirmed = the gateway rolls itself back.
--drill: no update and no confirmation, to prove the rollback. Restarts the gateway."""
import sys, time, datetime
from common import *
from collect import collect
def ok():
    c = [sh('ping -c3 -W2 1.1.1.1', 15)[0] == 0, sh('ping -c3 -W2 192.168.10.1', 15)[0] == 0,
         bool(sh('dig +short +time=3 +tries=2 opnsense.org @1.1.1.1', 10)[1]), bool(sh('dig +short +time=3 +tries=2 opnsense.org @192.168.10.217', 10)[1]),
         m1('wg show wg0 peers | wc -l | grep -qE "[ ]*[1-9]" && pgrep -q dnsmasq && pgrep -q mdns-repeater', 20)[0] == 0]
    return all(c), c
def devices(): return int(sh('/home/pi/opnsense-migration/sweep.sh /dev/shm/secwatch-sweep', 100)[1].split('\n')[-1] or 0)
def update(before, drill=False):
    """returns (result, text)"""
    good, c = ok(); n0 = devices()
    if not good: return 'skipped', f'house not healthy beforehand {c}'
    if before['config_backup'] == 'FAILED': return 'skipped', 'no config backup'
    be = f"pre-update-{datetime.datetime.now():%Y%m%d-%H%M}"; wait = 60 if drill else 2400
    rc, o = m1(f'''set -e; [ ! -e /root/update-guard/pending ]; bectl create {be}; mkdir -p /root/update-guard
echo "{be} {wait}" > /root/update-guard/pending
/usr/local/etc/rc.syshook.d/start/96-update-guard arm; sleep 1; pgrep -f '96-update-guard wait' >/dev/null && echo guarded''')
    if 'guarded' not in o: m1('rm -f /root/update-guard/pending'); return 'skipped', 'could not arm the automatic rollback'
    log(f'guard armed, restore point {be}, {n0} devices')
    if drill:
        t = time.time(); seen = False
        while time.time() - t < 600:
            time.sleep(10); r, o = m1('bectl list -H | grep -w NR | cut -f1; ls /root/update-guard/pending 2>/dev/null; true', 15)
            if o == be: seen = True; break
        g, c = ok(); return ('drill-ok' if seen and g else 'drill-FAILED'), f'running {o!r}, health {c}, after {time.time()-t:.0f}s'
    m1('configctl firmware update'); t = time.time(); time.sleep(20); quiet = 0
    while time.time() - t < 1800 and quiet < 4:
        r, o = m1('pgrep -f "firmware/(launcher|update).sh" >/dev/null && echo busy || echo idle', 15); quiet = quiet + 1 if o == 'idle' else 0; time.sleep(15)
    good = False
    for _ in range(12):
        good, c = ok()
        if good: break
        time.sleep(15)
    a = collect(); g, b = a['gateway'], before['gateway']; why = []
    if not good: why.append(f'health {c}')
    if 'error' in g: why.append(g['error'])
    else:
        if g['updates'] : why.append('updates still waiting')
        for k in ('open_from_internet', 'port_forwards', 'public_ipv6'):
            if g[k] != b[k]: why.append(f'{k} changed')
    n1 = max(devices(), devices())
    if n1 < n0 * 0.85: why.append(f'only {n1} of {n0} devices')
    if why: return 'rolling-back', '; '.join(why)
    m1('rm -f /root/update-guard/pending')
    old = sorted(x for x in m1("bectl list -H | cut -f1,2 | grep '^pre-update-' | grep -v '[NR]$' | cut -f1")[1].split('\n') if x)[:-3]
    for x in old: m1(f'bectl destroy {x}')  # keep the 3 newest restore points this script made
    return 'installed', f"{b['version']} -> {g['version']}, {n1} devices"
if __name__ == '__main__':
    r = update(collect(), '--drill' in sys.argv); log(f'gw_update {r}')
