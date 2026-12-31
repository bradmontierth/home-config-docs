#!/usr/bin/env python3
"""One-shot secret drop: paste a credential from another device into a 0600 file.

Binds to ONE address (the Tailscale IP, so the traffic is WireGuard-encrypted and nothing is
reachable from the LAN or internet), serves a single form at a random URL, writes the first
valid submission to the destination, then exits. Also exits on its own after TTL seconds.
The secret is never logged, echoed back, or put in a URL.

usage: secret_drop.py <dest_file> <bind_ip> [port] [ttl_seconds]
"""
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

dest = Path(sys.argv[1])
bind_ip = sys.argv[2]
port = int(sys.argv[3]) if len(sys.argv) > 3 else 8898
ttl = int(sys.argv[4]) if len(sys.argv) > 4 else 900
token = secrets.token_urlsafe(18)

FORM = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Secret drop</title>
<body style="font:18px system-ui;max-width:32rem;margin:3rem auto;padding:0 1rem">
<h2>Phone hotspot login</h2><p>Goes to <code>{dest}</code> on the Beelink (owner-only file). One use, then this page is gone.</p>
<form method=post autocomplete=off>
<p>Hotspot name, exactly as shown<input name=ssid autocapitalize=off autocorrect=off style="width:100%;font:18px monospace;padding:.6rem"><p>Hotspot password<input name=secret autocapitalize=off autocorrect=off style="width:100%;font:18px monospace;padding:.6rem">
<p><button style="font:18px system-ui;padding:.5rem 1.5rem">Save</button></form>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # no access log at all
        pass

    def _send(self, code, body):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != f"/{token}":
            return self._send(404, "not found")
        self._send(200, FORM.format(dest=dest))

    def do_POST(self):
        if self.path != f"/{token}":
            return self._send(404, "not found")
        length = min(int(self.headers.get("Content-Length", 0)), 8192)
        q = parse_qs(self.rfile.read(length).decode()); ssid = q.get("ssid", [""])[0].strip(); secret = q.get("secret", [""])[0].strip()
        if not (8 <= len(secret) <= 63) or not (1 <= len(ssid.encode()) <= 32) or any(c in ssid + secret for c in "\r\n"):
            return self._send(400, "Need the hotspot name and a password of 8 to 63 characters. Go back and try again.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(dest.parent, 0o700)
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"HOTSPOT_NAME={ssid}\nHOTSPOT_PASSWORD={secret}\n")
        self._send(200, f"<body style='font:18px system-ui;margin:3rem'>Saved. This page is now closed.")
        print(f"saved {len(secret)} chars to {dest}", flush=True)
        threading.Thread(target=self.server.shutdown, daemon=True).start()


server = HTTPServer((bind_ip, port), Handler)
threading.Timer(ttl, lambda: (print("expired unused", flush=True), server.shutdown())).start()
print(f"http://{bind_ip}:{port}/{token}", flush=True)
server.serve_forever()
os._exit(0)
