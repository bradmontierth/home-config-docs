# security-watch: nightly security check (beelink cron 03:20; 09:00 alerts if it stopped)
1. `collect.py`: facts only. Gateway updates/known flaws/open ports, beelink patches, Funnel links. Backs up the gateway config to `/home/pi/backups/opnsense` (secrets, newest 60).
2. `run.py`: when something changed, or weekly, a Claude searcher, then a separate Claude reviewer that sees only the facts and the searcher's claims.
   Both have web search and vendor sites only: no shell, files or gateway access. The reviewer returns decisions, nothing else.
3. `gw_update.py`: installs signed small OPNsense updates if the reviewer says so. Restore point first, checks after. Unconfirmed = `guard.sh` on the
   gateway goes back by itself. Only runs if `state/armed` exists. `--drill` proves the rollback (restarts the gateway). Never major releases.
4. Pushover only when needed. Reports: `state/report-*.json` ("Claude, review last night's security report"). Log: `state/watch.log`.

Open ports or public links changed on purpose? Delete `state/baseline.json`; the next run records the new normal.
Try it: `DRY=1 python3 run.py --full --no-install`. The beelink itself: Ubuntu security patches install themselves; Tailscale and reboots do not.

## gw_watch.py: every 5 minutes
Internet, name lookups (both AdGuards), DuckDNS address, WireGuard, DHCP, mDNS, temperature, disk, memory, drive. Read-only. Alerts after two bad checks, again every 12 h,
and once when fixed. Internet-down alerts arrive after recovery. Quiet while a gateway update is pending. Newest reading: `state/gw_last.json`.
Test: `DRY=1 STATE=t.json TEST='{"temp":"95"}' python3 gw_watch.py` twice.
