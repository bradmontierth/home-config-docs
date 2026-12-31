"""Plain facts, no AI: updates on offer, known flaws, what the internet can reach. Also backs up the gateway config."""
import hashlib, json, os, re, datetime, pathlib
from concurrent.futures import ThreadPoolExecutor
from common import *
def gateway():
    rc, o = m1('''rm -f /tmp/pkg_upgrade.json; configctl firmware check >/dev/null
i=0; sleep 3; while [ $i -lt 40 ] && { [ ! -s /tmp/pkg_upgrade.json ] || pgrep -f firmware/check.sh >/dev/null; }; do sleep 1; i=$((i+1)); done
echo @@ver; opnsense-version; echo @@upg; cat /tmp/pkg_upgrade.json; echo; echo @@audit; pkg audit -qF 2>/dev/null | sort -u
echo @@wan; pfctl -sr | grep -E 'pass in .*igc1' | sed -E 's/ (label|reply-to) ("[^"]*"|\\([^)]*\\))//g'; echo @@fwd; pfctl -sn | grep -E 'rdr.*igc1'; echo @@v6; ifconfig igc1 | grep 'inet6 2'; echo @@end''', 75)
    p = dict(re.findall(r'@@(\w+)\n(.*?)(?=\n?@@)', o, re.S))
    if rc or 'ver' not in p: return {'error': 'gateway did not answer the check'}
    try: u = json.loads(p.get('upg') or 'x')
    except Exception: u = {}
    pk = lambda k: [f"{x.get('name')} {x.get('current_version', x.get('old',''))} -> {x.get('new_version', x.get('new', x.get('version','')))}" for x in u.get(k) or [] if isinstance(x, dict)]
    return dict(version=p['ver'], update_server=u.get('connection', 'unreadable'), update_signature=u.get('repository', 'unreadable'), needs_reboot=u.get('needs_reboot'),
        updates=pk('upgrade_packages') + pk('new_packages') + pk('reinstall_packages') + pk('upgrade_sets'), major_upgrade=u.get('upgrade_major_version', ''),
        known_flaws=[x for x in p.get('audit', '').split('\n') if x], open_from_internet=[x for x in p.get('wan', '').split('\n') if x],
        port_forwards=[x for x in p.get('fwd', '').split('\n') if x], public_ipv6=bool(p.get('v6')))
def beelink():
    v = lambda c: sh(c)[1]
    pol = v('apt-cache policy tailscale'); inst, cand = (re.search(k + r': (\S+)', pol) for k in ('Installed', 'Candidate'))
    return dict(kernel_running=v('uname -r'), kernel_newest=v("ls /boot/vmlinuz-* | sort -V | tail -1 | sed 's/.*vmlinuz-//'"),
        reboot_required=os.path.exists('/var/run/reboot-required'),
        security_updates_waiting=[l.split('/')[0] for l in v('apt list --upgradable 2>/dev/null').split('\n') if '-security' in l],
        tailscale_installed=inst and inst[1], tailscale_offered=cand and cand[1], docker=v("docker version --format '{{.Server.Version}}'"))
def funnel():
    rc, o = sh('tailscale funnel status --json'); 
    try: h = json.loads(o)
    except Exception: return {'error': 'funnel status unreadable'}
    r = sorted(f"{p} -> {x.get('Proxy') or x.get('Path') or 'text'}" for w in (h.get('Web') or {}).values() for p, x in w.get('Handlers', {}).items())
    ports = sorted(h.get('TCP') or {}); allow = sorted(k for k, on in (h.get('AllowFunnel') or {}).items() if on)
    return dict(public_links=len(r), ports=ports, fingerprint=hashlib.sha256(json.dumps([r, ports, allow]).encode()).hexdigest()[:16])
def images():
    rc, o = sh("docker ps --format '{{.Names}}|{{.Image}}|{{.Label \"org.opencontainers.image.version\"}}'")
    keep = re.compile(r'home-?assistant|node-red|adguard|immich|caddy|grafana|unifi|homebridge|mosquitto|zigbee2mqtt|navidrome', re.I)
    return sorted({f"{i.split('@')[0]} {v}".strip() for n, i, v in (l.split('|') for l in o.split('\n') if l.count('|') == 2) if keep.search(i)})
def backup():
    rc, x = m1('cat /conf/config.xml', 20); d = pathlib.Path('/home/pi/backups/opnsense'); d.mkdir(mode=0o700, parents=True, exist_ok=True)
    if rc or '</opnsense>' not in x[-200:]: return 'FAILED'
    old = sorted(d.glob('config-*.xml')); x += '\n'
    if old and old[-1].read_text() == x: return 'unchanged'
    f = d / f"config-{datetime.datetime.now():%Y%m%d-%H%M}.xml"; os.close(os.open(f, os.O_CREAT | os.O_WRONLY, 0o600)); f.write_text(x)
    for k in old[:-59]: k.unlink()
    return 'saved'
def collect():
    with ThreadPoolExecutor() as ex:
        j = {k: ex.submit(f) for k, f in dict(gateway=gateway, beelink=beelink, funnel=funnel, images=images).items()}
        r = {k: v.result() for k, v in j.items()}
    r['config_backup'] = backup(); return r
if __name__ == '__main__': print(json.dumps(collect(), indent=1))
