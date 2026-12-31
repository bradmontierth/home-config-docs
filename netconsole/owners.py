"""Which company owns an internet address. Public-domain list from iptoasn.com, kept here in state/owners.db, so no address is ever sent out.
`python3 owners.py` downloads a fresh copy (weekly timer netconsole-owners); `python3 owners.py 1.1.1.1` looks one up. A bad download keeps the old copy."""
import gzip, io, ipaddress, os, re, sqlite3, sys, urllib.request
from common import STATE
FILE, URL = STATE / 'owners.db', 'https://iptoasn.com/data/ip2asn-v4.tsv.gz'
KNOWN = [(r'^anthropic', 'Anthropic (Claude)'), (r'^amazon', 'Amazon cloud'), (r'^google-cloud', 'Google cloud'), (r'^google', 'Google'), (r'linode|akamai connected cloud', 'Linode'), (r'^akamai', 'Akamai'), (r'^cloudflare', 'Cloudflare'), (r'^microsoft', 'Microsoft'), (r'^apple-', 'Apple'), (r'^alibaba', 'Alibaba cloud'), (r'^tencent', 'Tencent cloud'), (r'^digitalocean', 'DigitalOcean'), (r'^tesla ', 'Tesla'), (r'^facebook', 'Meta (Facebook)'), (r'netflix', 'Netflix'), (r'^chinanet|no\.31, ?jin-rong', 'China Telecom'), (r'^china169', 'China Unicom'), (r'^hinet', 'Chunghwa Telecom'),
    (r'^(censys|shadowserver|onyphe|modat|driftnet|alphastrike|recordedfuture|as-bitsight|shodan)', 'an internet scanning service')]
def tidy(d):
    for pat, n in KNOWN:
        if re.search(pat, d, re.I): return n
    d = d.split('networkdescr:')[0]; n = d.split(' - ', 1)[1] if ' - ' in d else d.split(' ', 1)[-1]
    return re.sub(r'[\s,]+(inc|llc|ltd|limited|gmbh|co|corp|corporation|b\.?v|s\.?r\.?l|sas|pbc|pte|pty|s\.?a|company)\.?(?=$|[\s,])', '', n, flags=re.I).strip(' ,.') or d
def fetch():
    with urllib.request.urlopen(urllib.request.Request(URL, headers={'User-Agent': 'curl/8'}), timeout=60) as r: raw = r.read(40_000_000)
    n4, rows, names = lambda s: int(ipaddress.IPv4Address(s)), [], {}
    with gzip.open(io.BytesIO(raw), 'rt', errors='replace') as f:
        for i, l in enumerate(f):
            if i > 2_000_000: raise ValueError('far too long')
            a, b, asn, _, d = l.rstrip('\n').split('\t')
            if asn == '0': continue
            a, b, n = n4(a), n4(b), names.setdefault(d, tidy(d)[:60])
            if rows and rows[-1][2] == n and rows[-1][1] + 1 == a: rows[-1][1] = b
            else: rows.append([a, b, n])
    if len(rows) < 100_000: raise ValueError(f'only {len(rows)} ranges')
    t = FILE.with_suffix('.new'); t.unlink(missing_ok=True); c = sqlite3.connect(t); c.execute('create table o(a integer primary key, b int, n text)'); c.executemany('insert into o values(?,?,?)', rows); c.commit(); c.close()
    if Owners(t).get('1.1.1.1') != 'Cloudflare' or Owners(t).get('8.8.8.8') != 'Google': raise ValueError('known addresses came out wrong')
    os.replace(t, FILE); print(len(rows), 'ranges', FILE.stat().st_size // 1_000_000, 'MB')
class Owners:
    def __init__(s, f=FILE):
        try: s.c = sqlite3.connect(f'file:{f}?mode=ro&immutable=1', uri=True); s.c.execute('select 1 from o limit 1')
        except sqlite3.Error: s.c = None
        s.seen = {}
    def get(s, ip):
        if ip not in s.seen:
            try: v = int(ipaddress.IPv4Address(ip)); r = s.c and s.c.execute('select b,n from o where a<=? order by a desc limit 1', (v,)).fetchone(); s.seen[ip] = r[1] if r and r[0] >= v else ''
            except (ValueError, sqlite3.Error): s.seen[ip] = ''
        return s.seen[ip]
if __name__ == '__main__': print(Owners().get(sys.argv[1]) or 'unknown') if len(sys.argv) > 1 else fetch()
