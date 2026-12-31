# Host jobs (backups, garage car checks, beelink stats)

Replaced Node-RED `:1881` on 2026-12-31, so nothing with a web page can run commands on the beelink as `pi`.

- **Nightly backups:** `jobs.py list | run NAME | check | install`. Systemd user timers `hostjob-*`, logs `journalctl --user -u hostjob-NAME`. Each job must end cleanly and leave a new file of believable size, else Brad's phone gets an alert. At 08:00 `check` alerts if any job has no good run in 26 h.
- **`host-watch` (user service, `watch.py`):** `garageopen/big|small` starts `/home/pi/scripts/garage_car_check.py`. Every minute it publishes beelink stats on `pi/metrics/beelink`. Test copy: `HOSTWATCH_TEST=1`.
- **Storing stats and offline alerts:** "Device Monitoring" tab on Node-RED `:1880`.
- **Not moved:** Codex "hi" script, front door check (its Blue Iris and DeepStack addresses are gone), nightly copy of the 1881 flows, "Flow 1" experiments. All flows are in `/home/pi/backups/nodered-1881-retire/flows-20261231.json` (private: holds old keys).

Going back: `sudo systemctl enable --now nodered`, turn the wanted nodes on in `:1881`, and disable the matching timer or `host-watch` so nothing runs twice.
