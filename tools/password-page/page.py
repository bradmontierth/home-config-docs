"""A one-time page where Brad picks a password, so it never appears in a chat. Needs a network-console sign-in; stops after use or 24 h.
serve(title, intro, setter, least, done, link): setter(password) returns True when the password works."""
import html, json, os, re, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
NC = Path(__file__).resolve().parents[2] / 'netconsole'; sys.path.insert(0, str(NC))
import auth
def serve(title, intro, setter, least=10, done='Done.', link=None, user='brad', simple=False):
    one, t = threading.Lock(), html.escape(title)
    HEAD = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><title>{t}</title><link rel="stylesheet" href="style.css"></head><body class="gate"><main><h1>{t}</h1>'
    OUT = HEAD + '<p class="dim">Sign in to the network console first, then reload this page.</p><p style="margin-top:14px"><a href="http://192.168.10.217:8820/">Open the console</a></p></main></body></html>'
    FORM = HEAD + f'''<p class="dim">{html.escape(intro)}</p><form id="f"><input class="sr" name="username" autocomplete="username" value="{html.escape(user)}" tabindex="-1" aria-hidden="true" readonly>
<label for="pw">Password</label><input id="pw" type="password" autocomplete="new-password" required><label for="again">Password again</label><input id="again" type="password" autocomplete="new-password" required><p id="err" role="alert"></p><button>Set password</button></form></main><script src="page.js"></script></body></html>'''
    JS = f'const LEAST={least},SIMPLE={json.dumps(simple)},DONE={json.dumps(done)},LINK={json.dumps(link)};' + '''const $=s=>document.querySelector(s),err=t=>{$('#err').textContent=t},b=$('#f button');if(b){$('#pw').focus();
$('#f').onsubmit=async e=>{e.preventDefault();err('');const password=$('#pw').value;if(password.length<LEAST)return err('Use at least '+LEAST+' characters.');if(new TextEncoder().encode(password).length>72)return err('That is too long. Use 72 characters or fewer.');if(SIMPLE&&!/^[A-Za-z0-9._-]+$/.test(password))return err('Use only letters, numbers, dashes, dots and underscores.');if(password!==$('#again').value)return err('The two passwords do not match.');
b.disabled=true;b.textContent='Setting it, about 10 seconds';try{const r=await fetch('set',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password})}),j=await r.json();if(r.ok){const p=document.createElement('p');p.textContent=DONE+' ';if(LINK){const a=document.createElement('a');a.href=LINK;a.textContent='Open it';p.append(a)}$('#f').replaceWith(p);return}err(j.error)}catch{err('No answer. Try again.')}b.disabled=false;b.textContent='Set password'}}'''
    class H(BaseHTTPRequestHandler):
        timeout = 20; server_version = 'setup'; sys_version = ''
        def log_message(s, *a): pass
        def send(s, code, body, kind):
            s.send_response(code)
            for k, v in {'Content-Type': kind, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'"}.items(): s.send_header(k, v)
            s.end_headers(); s.wfile.write(body)
        def ok(s):
            m = re.search(r'(?:^|;\s*)netconsole=([\w-]+)', s.headers.get('Cookie', ''))
            return re.match(r'192\.168\.(10|3)\.\d+$', s.client_address[0]) and re.fullmatch(r'192\.168\.10\.217:\d+', s.headers.get('Host', '')) and auth.valid(m and m[1])
        def do_GET(s):
            f = {'/style.css': ('style.css', 'text/css'), '/archivo.woff2': ('archivo.woff2', 'font/woff2')}.get(s.path)
            if f: return s.send(200, (NC / 'www' / f[0]).read_bytes(), f[1])
            if s.path == '/page.js': return s.send(200, JS.encode(), 'text/javascript')
            s.send(200, (FORM if s.ok() else OUT).encode(), 'text/html; charset=utf-8')
        def do_POST(s):
            say = lambda c, **k: s.send(c, json.dumps(k).encode(), 'application/json')
            if s.path != '/set' or not s.ok() or s.headers.get('Origin') != 'http://' + s.headers['Host']: return say(403, error='Sign in to the network console first.')
            try: pw = json.loads(s.rfile.read(min(int(s.headers.get('Content-Length', 0)), 4096)))['password']; assert isinstance(pw, str) and len(pw) >= least and (not simple or re.fullmatch(r'[A-Za-z0-9._-]+', pw)) and len(pw.encode()) <= 72
            except Exception: return say(400, error=f'Use {least} to 72 characters.')
            try:
                with one: good = setter(pw)
            except Exception as e: print('error', type(e).__name__, flush=True); good = False
            print('password set' if good else 'failed, old config kept', flush=True)
            if not good: return say(500, error='That did not work. The old settings are back.')
            say(200); threading.Thread(target=s.server.shutdown).start()
    srv = ThreadingHTTPServer(('192.168.10.217', int(os.environ.get('PORT', '8821'))), H); t = threading.Timer(86400, srv.shutdown); t.daemon = True; t.start(); srv.serve_forever()
