# House network console

http://192.168.10.217:8820 (main network and WireGuard only, view-only, no login). Built 2026-12-31.

- `collector.py` (user service `netconsole-collector`): every minute pipes `gateway_read.py` to the OPNsense box over ssh (nothing installed there), pings known devices, writes `state/console.db`. Uses the gateway's root key.
- `web.py` (user service `netconsole-web`): serves `www/`. Reads the database and AdGuard's query log; never touches the gateway key. Refuses other source networks (IoT can otherwise reach every beelink port) and unknown Host headers.
- `names.json`: name overrides by address. Other names come from the gateway's DHCP reservations.
- `state/` (not in git): `console.db`, `known_ips.json` (public addresses of our own remote machines), `always_on.json` (devices that answered before the swap).

Rules worth knowing
- Offline = no ping reply and no fresh ARP entry for 10 min. "Always on" devices raise a warning; others join that list after a day of answering 98% of checks. Dropped after 7 days offline.
- Presence uses the gateway's ARP table plus this machine's own neighbour table: the gateway forgets main-network devices that never talk through it.
- 1000px and wider gets the desktop layout (`www/desk.js`); narrower gets the phone pages in `www/app.js`.
- Look: the dark header is a switch front with one port per known device (green on, dark off, amber = an always-on device that stopped answering). Font is Archivo, served from `www/` (licence beside it). Everything restyles from the variables at the top of `style.css`.
- Counts leave out broadcast/multicast and leftover TCP packets of closed connections.
- Sites and destinations are hidden for phones, tablets and laptops (`PERSONAL` in web.py), also in the API.
- Keeps blocks 14 days, traffic 8 days, timeline 60 days.
- No `NoNewPrivileges` on the collector: it breaks `ping`, and every device looks offline.

Test one pass: `ONCE=1 python3 collector.py` in a copy of this directory (needs `../security-watch/state` beside it).
Not included: per-device data use (needs NetFlow on the gateway), switch port and Wi-Fi signal (needs the UniFi controller), lookups answered by the backup AdGuard.
