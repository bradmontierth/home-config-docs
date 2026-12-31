# Gateway recovery guide

Read this first if the house network or internet is broken, or if you were opened from the Claude app through Remote Control
("Beelink backup"). Brad is probably on a phone, possibly on cellular, and may be stressed: short steps, one at a time.

## Which gateway is live?
`ip neigh show 192.168.10.1`: MAC `38:05:25…` = the M1 Plus (OPNsense). `78:45:58…` = the UDM Pro (old, failing flash).
**Swapped to the M1 on 2026-12-30 at 19:14; the UDM is unplugged in the basement as the spare.** Plan and rules in `opnsense-migration-plan.md`. Two boxes must never both run as 192.168.10.1.

## Reach OPNsense
`M1_HOST=192.168.10.1 /home/pi/opnsense-migration/m1.sh 'cmd'` or `… m1sh.sh < script` (root's shell is csh, m1sh runs sh).
Before the swap it is on the bench at 192.168.10.231. Works over the USW-24 with no internet, as long as both boxes have addresses.
- Health: `pfctl -s info`, `ifconfig igc1`, `netstat -rn4`, `ping 1.1.1.1`, `configctl service list`, `/var/log/system/latest.log`, `/var/log/filter/latest.log`
- Port map: `igc0` = LAN trunk to USW-24 port 1; `igc1` = WAN (taped port) to the All West fiber box, using the UDM's old MAC.
- Boot environments (`bectl list`): `house-build` = the live house setup; `default` = bench test setup, NOT a working house gateway.
- Config history: `/conf/backup/`. Clean house config copy: newest `/home/pi/opnsense-migration/house-config-*.xml` (holds secrets).

## Rule: every firewall or network change undoes itself
Before changing: copy `/conf/config.xml`, then start a `daemon` job on the box that restores the copy and reloads after 5 minutes
unless a confirm file exists. Create the confirm file only after checking internet, DNS, and that you can still connect.

## Swap status and history
Live page: http://192.168.10.217:8813/cutover.html (works without internet). Log: `/home/pi/opnsense-migration/cutover.log`.
Device baseline: `/home/pi/opnsense-migration/up-before.txt`; compare with `sweep.sh <file>`.

## Roll back to the UDM
1. Unplug the M1's power.
2. Cable from the M1's untaped port → UDM port 8. Cable from the taped port → UDM port 9.
3. Plug in the UDM, wait 10 minutes. A restart normally revives its storage and gets a fresh 24 h lease.

## Internet down but the LAN fine
OPNsense has a WAN address and can reach its WAN gateway? If not, power-cycle the fiber box for 30 s. All West: 866-255-9378.

## Backup access
- Remote Control: user service `claude-remote-control` (auto mode, restarts itself; it exits after ~10 min offline and retries).
- Home Agent needs the LAN or VPN. The beelink is on Tailscale as `beelink`, which only helps while the beelink has internet.
- Laptop kit (first choice): `tools/laptop-kit/`, on the Windows laptop at `~/home-recovery`, synced daily. Laptop on the phone hotspot plus
  Ethernet into a free USW-24 port (9-23). Works even if the beelink is down.
- Phone hotspot failover for the beelink itself: built in `tools/hotspot-failover/`, NOT installed (Brad chose the laptop route 2026-12-30).

## Updates
`security-watch/` may install small OPNsense updates at about 03:30. Each makes a boot environment `pre-update-DATE` first; an unconfirmed update
returns to it by itself. By hand: `bectl activate pre-update-DATE && shutdown -r now`. Stop a pending rollback: `rm /root/update-guard/pending`.
