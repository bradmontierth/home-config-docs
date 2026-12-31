# House network console

http://192.168.10.217:8820 (main network and WireGuard only, view-only, password). Built 2026-12-31.

- `collector.py` (user service `netconsole-collector`): every minute pipes `gateway_read.py` to the OPNsense box over ssh (nothing installed there), pings known devices, writes `state/console.db`. Uses the gateway's root key.
- `web.py` (user service `netconsole-web`): serves `www/`. Reads the database and AdGuard's query log; never touches the gateway key. Refuses other source networks (IoT can otherwise reach every beelink port) and unknown Host headers.
- `auth.py`: one house password (scrypt hash in `state/auth.json`), 30-day sessions, 8 wrong tries per address locks it for 15 min. Forgotten password: `python3 auth.py reset` prints a one-time setup code. For screenshots: `python3 auth.py session` prints a 10-minute token; send it as cookie `netconsole`. Plain http, so the password is readable on the wire inside the main network.
- AdGuard needs a login since 2026-12-31. The console uses its own (`console`, password in `~/cecret_lake/adguard/console_password`); Brad's is `brad`. Change either with `tools/adguard-login/adguard_login.py`.
- `names.json`: name overrides by address. Other names come from the gateway's DHCP reservations.
- `state/` (not in git): `console.db`, `known_ips.json` (public addresses of our own remote machines), `always_on.json` (devices that answered before the swap).

Rules worth knowing
- Offline = no ping reply and no fresh ARP entry for 10 min. "Always on" devices raise a warning; others join that list after a day of answering 98% of checks. Dropped after 7 days offline.
- Presence uses the gateway's ARP table plus this machine's own neighbour table: the gateway forgets main-network devices that never talk through it.
- 1000px and wider gets the desktop layout (`www/desk.js`); narrower gets the phone pages in `www/app.js`.
- Device panel: a device opens beside the page you are on (`#blocked/device/<id>`), never by switching tabs (Brad, 2026-12-31). From Blocked it shows the refused traffic first and uses the same time range. On a phone it is a full page, and Back returns to the same spot.
- Names for outside addresses, in order: AdGuard lookups (device panel only), reverse DNS (blocked addresses only), then the owning company from `owners.py` (public-domain iptoasn.com list in `state/owners.db`, refreshed weekly by `netconsole-owners.timer`; lookups stay on the beelink).
- Look: the dark header is a switch front with one port per known device (green on, dark off, amber = an always-on device that stopped answering). Font is Archivo, served from `www/` (licence beside it). Everything restyles from the variables at the top of `style.css`.
- Counts leave out broadcast/multicast and leftover TCP packets of closed connections.
- Sites and destinations show for every device, phones and laptops included (Brad, 2026-12-31), so nothing but the sign-in page and static files is served without a session.
- Keeps blocks 14 days, traffic 8 days, timeline 60 days.
- No `NoNewPrivileges` on the collector: it breaks `ping`, and every device looks offline.

Test one pass: `ONCE=1 python3 collector.py` in a copy of this directory (needs `../security-watch/state` beside it).
Not included: per-device data use (needs NetFlow on the gateway), switch port and Wi-Fi signal (needs the UniFi controller), lookups answered by the backup AdGuard.
