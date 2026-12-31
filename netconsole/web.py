"""Read-only web page for the network console. Reads state/console.db and AdGuard; holds no gateway login and changes nothing (its AdGuard login could, AdGuard has no view-only accounts)."""
import base64, re, threading, urllib.parse, urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from common import *
import auth
from owners import Owners
BIND, PORT = os.environ.get('BIND', '192.168.10.217'), int(os.environ.get('PORT', '8820'))
ALLOWED = re.compile(r'^(192\.168\.(10|3)\.\d+|127\.0\.0\.1)$')      # main network and VPN only
HOSTS = re.compile(r'^(192\.168\.10\.217|127\.0\.0\.1|localhost)(:\d+)?$')
COOKIE = 'netconsole'   # browsers send cookies to every port of a host, so the name must be ours alone
ADG, ADG_PW = 'http://127.0.0.1:81/control/querylog', '/home/pi/cecret_lake/adguard/console_password'   # login made by tools/adguard-login
OWNERS = [(r'amazonaws|\.aws', 'Amazon cloud'), (r'1e100|google|gvt', 'Google'), (r'akamai', 'Akamai'), (r'cloudflare', 'Cloudflare'), (r'azure|microsoft|msedge', 'Microsoft'), (r'apple|icloud', 'Apple'), (r'aliyun|alibaba', 'Alibaba cloud'), (r'tencent|qcloud', 'Tencent cloud'), (r'digitalocean', 'DigitalOcean'), (r'linode', 'Linode'), (r'shodan|censys|shadowserver|binaryedge|internet-measurement|stretchoid|onyphe', 'an internet scanning service')]
PORTS = {'icmp': 'ping', '22': 'remote login (SSH)', '23': 'Telnet', '25': 'email', '53': 'DNS', '80': 'web', '123': 'clock sync', '443': 'secure web', '445': 'Windows file sharing', '554': 'camera video', '1883': 'smart-home messages', '3389': 'Windows remote desktop', '5353': 'device discovery', '8080': 'web', '8443': 'secure web', '8883': 'cloud device messages', '41641': 'Tailscale'}
def since(h): return (datetime.now() - timedelta(hours=h)).strftime('%Y-%m-%dT%H')
def ep(s): return datetime.fromisoformat(s).timestamp() if s else 0
def kv(c, k, d=None):
    r = c.execute('select v from kv where k=?', (k,)).fetchone(); return json.loads(r[0]) if r else d
# broadcast and multicast is gadgets looking for each other, not phoning home
REAL = "late=0 and iface<>'igc1' and dst not like '%.255' and cast(dst as integer) not between 224 and 255"
WHY = {'Not the gateway': 'Gateway is off limits', 'Block everything else': 'No internet on this network', 'Cameras get no internet or local access': 'Camera, fully cut off'}
class Names:
    def __init__(s, c):
        s.dev = {}
        for r in c.execute('select ip,host,descr,vendor,mac from dev order by seen'): s.dev[r['ip']] = label(r)
        s.ptr = {r['ip']: r['name'] for r in c.execute('select ip,name from rdns')}; s.peers = kv(c, 'peers', {}); s.rules = kv(c, 'rules', {})
        s.peers |= load(STATE / 'known_ips.json') or {}; s.own = Owners()
    def ip(s, ip):
        if re.fullmatch(r'192\.168\.(10|20|30|40|3)\.1', ip): return 'the gateway'
        if ip in s.dev: return s.dev[ip]
        if ip in s.peers: return s.peers[ip] + ' (Tailscale)'
        a = int(ip.split('.')[0])
        if a >= 224 or ip.endswith('.255'): return 'everyone on its network'
        if ip.startswith(('192.168.', '10.')) or re.match(r'172\.(1[6-9]|2\d|3[01])\.', ip): return f'private address {ip}'
        n = s.ptr.get(ip, '')
        for pat, o in OWNERS:
            if re.search(pat, n, re.I): return o
        return n or s.own.get(ip) or ip
    def rule(s, rid, iface):
        t = s.rules.get(rid, '')
        if not t or t.startswith('Default deny'): return 'Not on the allowed list'
        t = re.sub(r'^\w+: ', '', t); t = t[0].upper() + t[1:]; return WHY.get(t, t)
def port(p, proto): return (PORTS.get(p) or f'port {p}') if p else PORTS.get(proto, proto.upper())
def label(r): return r['descr'] or r['host'] or (r['vendor'] if r['vendor'] and r['vendor'] != 'Private address' else '') or r['ip']
def device(r):
    d = {k: r[k] for k in ('mac', 'ip', 'host', 'vendor', 'seen', 'since', 'conns')}
    return d | dict(name=label(r), net=net(r['ip']), online=bool(r['online']), steady=bool(r['steady']), vpn=r['mac'].startswith('vpn:'))
def attention(c):
    out, now = [], time.time(); gw = kv(c, 'gw', {}); err = kv(c, 'error')
    if now - gw.get('time', 0) > 240: out.append(dict(level='bad', title='This page is out of date', text='The gateway has not been read since ' + datetime.fromtimestamp(gw.get('time', 0)).strftime('%-I:%M %p') + '.' + (f' {err[1]}' if err else '')))
    elif not gw.get('online'): out.append(dict(level='bad', title='Internet is not answering', text='The last one-minute check got no reply.'))
    for k, v in ((load(SEC / 'gw_last.json') or {}).get('bad') or {}).items(): out.append(dict(level='bad', title=f'Gateway check: {k}', text=str(v) or 'Failing right now.'))
    for r in c.execute('select * from dev where steady=1 and online=0 order by seen desc'):
        seen = r['seen'] or ep(c.execute('select max(last) from blk where src=?', (r['ip'],)).fetchone()[0])
        out.append(dict(level='warn', title=f'{label(r)} is not answering', mac=r['mac'], seen=seen, text='' if seen else 'Not seen since this page started watching.'))
    return out
def home(c):
    gw = kv(c, 'gw', {}); h = load(SEC / 'gw_last.json') or {}; r = h.get('readings', {}); s = since(24); sec = load(SEC / 'last.json') or {}
    rows = c.execute('select t,down,up,ping from sample where t>? order by t', (time.time() - 86400,)).fetchall(); b = {}
    for x in rows: b.setdefault(x['t'] // 300 * 300, []).append(x)
    n = lambda q, *a: c.execute(q, a).fetchone()[0] or 0
    rep = (sec.get('reported') or [''])[-1]
    return dict(now=time.time(), start=ep((c.execute('select min(hour) from blk').fetchone()[0] or since(0)) + ':00'), attention=attention(c), gw=gw, checks=r, checked=h.get('time'), traffic=[[t, max(x['down'] for x in v), max(x['up'] for x in v)] for t, v in sorted(b.items())],
        latest=dict(rows[-1]) if rows else None, online=n('select count(*) from dev where online=1 and mac not like "vpn:%"'), total=n('select count(*) from dev where mac not like "vpn:%"'),
        inside=n('select sum(n) from blk where hour>=? and ' + REAL, s), outside=n('select sum(n) from blk where hour>=? and late=0 and iface="igc1"', s),
        vpn=[device(r) for r in c.execute('select * from dev where mac like "vpn:%" order by seen desc')], security=dict(time=sec.get('reviewed'), text=rep))
def blocked(c, hours):
    N, s = Names(c), since(hours); dev = {}
    for r in c.execute('select src,dst,port,proto,rule,iface,sum(n) n,max(last) last from blk where hour>=? and ' + REAL + ' group by 1,2,3,4,5,6 order by n desc', (s,)):
        d = dev.setdefault(r['src'], dict(ip=r['src'], name=N.ip(r['src']), net=net(r['src']), n=0, last='', dst={}, ips=set(), why=N.rule(r['rule'], r['iface'])))
        d['n'] += r['n']; d['last'] = max(d['last'], r['last']); d['ips'].add(r['dst']); k = (N.ip(r['dst']), port(r['port'], r['proto'])); d['dst'][k] = d['dst'].get(k, 0) + r['n']
    macs = {r['ip']: r['mac'] for r in c.execute('select ip,mac from dev order by seen')}
    for d in dev.values():
        top = sorted(d.pop('dst').items(), key=lambda x: -x[1]); d['top'] = [[a, b, n] for (a, b), n in top[:1]]; d['others'] = len(top) - 1; far = len(d.pop('ips')); d['places'] = far if far > 50 and top[0][1] < d['n'] / 2 else 0; d['last'] = ep(d['last']); d['mac'] = macs.get(d['ip'])
    out = {}
    for r in c.execute('select src,port,proto,sum(n) n,max(last) last from blk where hour>=? and iface="igc1" and late=0 group by 1,2,3 order by n desc', (s,)):
        o = out.setdefault(r['src'], dict(ip=r['src'], name=N.ip(r['src']), n=0, ports=set(), last='', ours=r['src'] in N.peers, ts=False)); o['n'] += r['n']; o['last'] = max(o['last'], r['last']); o['ts'] |= r['port'] == '41641' and r['n'] > 20
        if len(o['ports']) < 40: o['ports'].add(port(r['port'], r['proto']))
    top = sorted(out.values(), key=lambda o: -o['n'])
    late = c.execute('select sum(n) from blk where hour>=? and late=1', (s,)).fetchone()[0] or 0
    want, seen = [], set()
    for w in c.execute('select port,proto,sum(n) n,count(distinct src) s from blk where hour>=? and iface="igc1" and late=0 group by 1,2 order by s desc limit 12', (s,)):
        if (t := port(w['port'], w['proto'])) not in seen and len(want) < 6: seen.add(t); want.append([t, w['s'], w['n']])
    return dict(devices=sorted(dev.values(), key=lambda d: -d['n']), late=late, sources=len(out), outside=[o | dict(ports=sorted(o['ports'])[:3], nports=len(o['ports']), last=ep(o['last'])) for o in top[:12]], wanted=want)
CACHE, LOCK = {}, threading.Lock()
def adguard(q):
    r = urllib.request.Request(ADG + '?' + urllib.parse.urlencode(q), headers={'Authorization': 'Basic ' + base64.b64encode(('console:' + open(ADG_PW).read().strip()).encode()).decode()})
    return json.load(urllib.request.urlopen(r, timeout=30))
def lookups(ip):
    with LOCK:
        hit = CACHE.get(ip)
        if hit and time.time() - hit[0] < 45: return hit[1]
    rows, older, t0 = [], '', time.time()
    for _ in range(3):
        q = dict(limit=500, search=f'"{ip}"') | (dict(older_than=older) if older else {})
        d = adguard(q); rows += [x for x in d.get('data') or [] if x['client'] == ip]; older = d.get('oldest')
        if not older or len(d.get('data') or []) < 500 or time.time() - t0 > 5: break   # short page: the whole log was searched; slow: enough
    sites, ipn = {}, {}
    for x in rows:
        n = x['question']['name']; s = sites.setdefault(n, [n, 0, x['time'], x['reason'].startswith('Filtered')]); s[1] += 1
        for a in x.get('answer') or []:
            if a.get('type') == 'A': ipn.setdefault(a['value'], n)
    out = dict(sites=sorted(sites.values(), key=lambda s: -s[1])[:100], oldest=rows[-1]['time'] if rows else None, count=len(rows), ipn=ipn)
    with LOCK:
        if len(CACHE) > 200: CACHE.clear()
        CACHE[ip] = (time.time(), out)
    return out
RANGE = {'1': 1, '24': 23, '168': 167}
def one(c, mac, h=23):
    r = c.execute('select * from dev where mac=?', (mac,)).fetchone()
    if not r: return None
    N, ip, s = Names(c), r['ip'], since(h); d = device(r) | dict(first=r['first'])
    who = N.ip
    b = [dict(to=who(x['dst']), ip=x['dst'], port=port(x['port'], x['proto']), n=x['n'], last=ep(x['last']), why=N.rule(x['rule'], x['iface'])) for x in c.execute('select dst,port,proto,rule,iface,sum(n) n,max(last) last from blk where src=? and hour>=? and ' + REAL + ' group by 1,2,3,4,5 order by n desc limit 12', (ip, s))]
    hrs = {x[0]: x[1] for x in c.execute('select hour,sum(n) from blk where src=? and hour>=? and ' + REAL + ' group by 1', (ip, s))}
    w = 6 if h > 23 else 1 # a week is drawn in 6-hour steps
    d['hours'] = [[ep(since(i + w - 1) + ':00'), sum(hrs.get(since(j), 0) for j in range(i, i + w))] for i in range(h - w + 1, -1, -w)] if h > 1 else []; d['blockedN'] = sum(hrs.values()); d['blocked'] = b
    d['live'] = [dict(to=who(x['dst']), ip=x['dst'], port=port(x['port'], x['proto']), n=x['n']) for x in c.execute('select * from conn where src=? order by n desc limit 50', (ip,))]
    d['wg'] = next((w for w in kv(c, 'wg', []) if w[0] == ip), None) if d['vpn'] else None
    d['events'] = [dict(x) for x in c.execute('select t,kind,text from ev where mac=? order by t desc limit 12', (mac,))]
    return d
def dns(c, mac):
    r = c.execute('select * from dev where mac=?', (mac,)).fetchone()
    if not r: return None
    return lookups(r['ip'])
class H(BaseHTTPRequestHandler):
    server_version = 'console'; sys_version = ''; timeout = 20
    def log_message(s, *a): pass
    def send(s, code, body, kind='application/json', cookie=None):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        s.send_response(code); s.send_header('Content-Type', kind); s.send_header('Content-Length', str(len(b))); s.send_header('Cache-Control', 'no-store'); s.send_header('X-Content-Type-Options', 'nosniff'); s.send_header('X-Frame-Options', 'DENY'); s.send_header('Referrer-Policy', 'no-referrer')
        if cookie is not None: s.send_header('Set-Cookie', f'{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; Max-Age={auth.DAYS * 86400 if cookie else 0}')
        s.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'none'"); s.end_headers(); s.wfile.write(b)
    def allowed(s): return ALLOWED.match(s.client_address[0]) and HOSTS.match(s.headers.get('Host', ''))
    def token(s):
        m = re.search(rf'(?:^|;\s*){COOKIE}=([\w-]+)', s.headers.get('Cookie', '')); return m[1] if m else ''
    def do_POST(s):
        s.close_connection = True; path = urllib.parse.urlparse(s.path).path; ip = s.client_address[0]
        if not s.allowed() or s.headers.get('Origin') != 'http://' + s.headers['Host']: return s.send(403, {'error': 'Open the console directly from the main network or the VPN.'})
        try:
            n = int(s.headers.get('Content-Length', 0)); assert 0 <= n <= 4096
            b = json.loads(s.rfile.read(n) or b'{}'); pw, code = b.get('password', ''), b.get('code', ''); assert isinstance(pw, str) and isinstance(code, str)
        except (ValueError, AssertionError, AttributeError): return s.send(400, {'error': 'That request was not understood.'})
        if path == '/api/logout':
            if s.token(): auth.end(s.token())
            return s.send(200, {}, cookie='')
        if path == '/api/setup':
            if len(pw) < 10: return s.send(400, {'error': 'Use at least 10 characters.'})
            ok, bad = auth.attempt(ip, lambda: auth.setup(code, pw)), 'That setup code is wrong or has expired.'
        elif path == '/api/login': ok, bad = auth.attempt(ip, lambda: auth.login(pw)), 'Wrong password.'
        else: return s.send(404, {'error': 'not found'})
        if ok is None: return s.send(429, {'error': 'Too many wrong tries. Wait 15 minutes.'})
        if not ok: print('sign-in refused', ip, flush=True); return s.send(401, {'error': bad})
        s.send(200, {}, cookie=auth.new_session(auth.DAYS * 86400))
    def do_GET(s):
        if not s.allowed(): return s.send(403, {'error': 'Only from the main network or the VPN.'})
        u = urllib.parse.urlparse(s.path); q = dict(urllib.parse.parse_qsl(u.query))
        f = {'/': ('index.html', 'text/html; charset=utf-8'), '/login.js': ('login.js', 'text/javascript; charset=utf-8'), '/desk.js': ('desk.js', 'text/javascript; charset=utf-8'), '/archivo.woff2': ('archivo.woff2', 'font/woff2'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8')}.get(u.path)
        known = auth.valid(s.token())
        if u.path == '/' and not known: return s.send(200, (HERE / 'www' / 'login.html').read_bytes().replace(b'{{MODE}}', b'login' if auth.is_set() else b'setup'), f[1])
        if f: return s.send(200, (HERE / 'www' / f[0]).read_bytes(), f[1])
        if not known: return s.send(401, {'error': 'Sign in first.'})
        c = db(True)
        try:
            if u.path == '/api/home': r = home(c)
            elif u.path == '/api/devices': 
                n = {x[0]: x[1] for x in c.execute('select src,sum(n) from blk where hour>=? and ' + REAL + ' group by 1', (since(23),))}
                r = [device(x) | dict(blocked=n.get(x['ip'], 0)) for x in c.execute('select * from dev where mac not like "vpn:%" order by online desc, seen desc')]
            elif u.path == '/api/device': r = one(c, q.get('mac', ''), RANGE.get(q.get('hours'), 23))
            elif u.path == '/api/dns': r = dns(c, q.get('mac', ''))
            elif u.path == '/api/blocked': r = blocked(c, RANGE.get(q.get('hours'), 23))
            elif u.path == '/api/events': r = [dict(x) for x in c.execute('select t,kind,mac,text,major from ev where major>=? order by t desc limit 200', (0 if q.get('all') else 1,))]
            else: r = None
            s.send(200 if r is not None else 404, r if r is not None else {'error': 'not found'})
        except Exception as e:
            print('error', u.path, repr(e), flush=True); s.send(500, {'error': 'Could not read the data.'})
        finally: c.close()
if __name__ == '__main__':
    print(f'http://{BIND}:{PORT}', flush=True); ThreadingHTTPServer((BIND, PORT), H).serve_forever()
