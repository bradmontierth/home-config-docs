# UDM Pro internal flash: failure, watchdog, recovery

The UDM Pro (`ssh udmp`, 192.168.10.1) runs from a ~16 GB internal flash behind a
USB bridge (`/dev/boot`, partitions boot3-boot6). It is suspected to be failing.

## Incidents

- 2026-12-15 23:41: kernel panic, self-rebooted. `/var/log/ramoops` on the UDM
  shows SQUASHFS and EXT4 I/O errors on boot6 before the panic.
- 2026-12-25 10:10:48: all logging stopped. Routing carried on from RAM.
- 2026-12-26 23:42: WAN dropped, in the same minute as the 12-hourly ISP lease
  renewal. Likely an unapplied renewal; not provable, nothing was logged.
- 2026-12-27 07:42: Brad pulled power; WAN back 07:44. Config intact.

Firmware was 6.0.19 (installed 2026-11-27) both times, so a bug is possible, but
matching reports on older firmware were blamed on failing flash. Plan: replace it.
Decided 2026-12-27: self-built OPNsense box (N150), UniFi OS Server on the Beelink (not tank).

## Watchdog

`udm-flash-watch/udm_flash_watch.sh`, Beelink cron every 5 min. Over SSH it does a
synced 4 KB write on /var/log, /data and /persistent, one uncached raw read, and
counts kernel storage errors. Pushover after 2 failed checks, or 3 if the UDM
answers ping but SSH hangs; repeats every 12 h; one message on recovery. A fully
unreachable UDM is only logged. Log: `watch.log` (SLOW = probe took 15 s or more).

## If it alerts

Internet may last about a day. Pull the plug and reconnect; a soft reboot may hang.
Take a fresh backup once it is up.

## Backups

`/home/pi/backups/unifi/*.unf` (mode 600; contains Wi-Fi passwords, keep out of git).
Manual copies, NOT in the nightly offsite archive. The UDM's own autobackups are
monthly and sit on the suspect flash. Make another: `tools/unifi_api.py` login, POST
`cmd/backup {"cmd":"backup","days":0}`, then GET `/proxy/network` + the returned URL.
Covers the Network app only, not Protect/Access/Talk or UniFi OS users.
