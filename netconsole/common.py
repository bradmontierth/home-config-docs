import json, os, re, sqlite3, time
from pathlib import Path
HERE = Path(__file__).resolve().parent; STATE = HERE / 'state'; DB = STATE / 'console.db'
SEC = HERE.parent / 'security-watch' / 'state'
NETS = {'10': 'Main', '20': 'Guest', '30': 'NoT', '40': 'IoT', '3': 'VPN'}
IFACE = {'igc0': 'Main', 'igc1': 'Internet', 'vlan0.20': 'Guest', 'vlan0.30': 'NoT', 'vlan0.40': 'IoT', 'wg0': 'VPN'}
def net(ip): return NETS.get(ip.split('.')[2], '?') if ip.startswith('192.168.') else ''
def load(p, d=None):
    try: return json.loads(Path(p).read_text())
    except (OSError, ValueError): return d
SCHEMA = '''
create table if not exists dev(mac text primary key, ip text, host text, descr text, vendor text, first real, seen real, online int, since real, steady int default 0, obs int default 0, hits int default 0, conns int default 0);
create table if not exists blk(hour text, iface text, rule text, proto text, src text, dst text, port text, late int, n int, first text, last text, primary key(hour, iface, rule, proto, src, dst, port, late)) without rowid;
create index if not exists blk_src on blk(src, hour);
create table if not exists ev(id integer primary key, t real, kind text, mac text, text text, major int);
create index if not exists ev_t on ev(t);
create table if not exists conn(src text, dst text, port text, proto text, n int);
create table if not exists sample(t integer primary key, down real, up real, ping real, load real);
create table if not exists kv(k text primary key, v text);
create table if not exists rdns(ip text primary key, name text, t real);
'''
def db(ro=False):
    c = sqlite3.connect(f'file:{DB}?mode=ro' if ro else DB, uri=ro, timeout=20); c.row_factory = sqlite3.Row
    if not ro: c.execute('pragma journal_mode=wal'); c.executescript(SCHEMA)
    return c
