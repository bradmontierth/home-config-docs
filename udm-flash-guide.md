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
- 2026-12-27 ~09:20: flash dropped off the USB bridge again, under 2 h after boot. Logs
  and overlay read-only, controller UI/API returns 500, Protect down (kitchen camera
  192.168.30.47 depends on Protect). Watchdog alerted 09:30. Routing still up.

Firmware was 6.0.19 (installed 2026-11-27) both times, so a bug is possible, but
matching reports on older firmware were blamed on failing flash. Plan: replace it.
Decided 2026-12-27: OPNsense on bare metal on a Minisforum M1 Plus (i5-12600H, 16 GB,
dual 2.5 GbE; bought, due 2026-12-29), UniFi OS Server on the Beelink (not tank), and a
UniFi USW-24 (bought) for the basement. Two TL-SG108s chained can stand in until it arrives.

## Replacement controller (trial passed 2026-12-27, currently stopped)

`/home/pi/unifi-os-server/docker-compose.yml` (not in git; `state/` holds secrets).
Own LAN IP 192.168.10.3 via macvlan; the Beelink itself uses https://10.99.3.3/.

- DNS must not be .217: a macvlan container cannot reach its own host. Uses .187, 1.1.1.1.
- The image bundles Network 10.6.109. The version lists do not offer 11.x, so install it with
  `uos runnable install unifi --direct-url <deb>`; URL from fw-update.ubnt.com
  (product unifi, platform uos-deb13-amd64). If a try hangs after downloading, delete
  `/data/uos/downloads/unifi_*.deb` before retrying (else "range not satisfiable").
- Restarting the container keeps Network 11. RECREATING it (compose up after an edit, image
  update) reverts to 10.6.109 under an 11.x database: reinstall 11.x straight after.
- Restored `network-20261227-0756.unf` with the container off the LAN: 4,831 of 4,852 rows
  identical, the UDM's own device entry is dropped by design, no switch or AP touched.
  Recheck script: `/home/pi/unifi-os-server/tools/compare_backup.py` (wants the decrypted
  backup at /tmp/r_cmp.zip; delete that afterwards, it contains Wi-Fi passwords).
- The container is still detached from the LAN and `restart: "no"`. It holds the real
  adopted devices, so do NOT reattach it while the UDM controller is in use. No UniFi OS
  owner account exists yet. At cutover: restore a newer backup if there is one, reattach,
  create the owner, point devices at http://192.168.10.3:8080/inform, `unless-stopped`.

Full gateway migration plan: `opnsense-migration-plan.md`.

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
