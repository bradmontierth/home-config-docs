# UDM Pro → OPNsense migration plan

Written 2026-12-27 from the UniFi backup of that morning. Status: PLAN, nothing cut over.
Background, incidents and controller trial: `udm-flash-guide.md`.

- **New gateway:** Minisforum M1 Plus (i5-12600H, 16 GB, dual 2.5 GbE), OPNsense 26.7 on bare metal. Due 2026-12-29.
- **UniFi controller:** Docker on the Beelink, `/home/pi/unifi-os-server`, 192.168.10.3 (not tank). Trial passed.
- **Switches and AP stay.** USW-24 replaces the interim TP-Link switches when it arrives.
- **Working files:** `/home/pi/opnsense-migration/` (not in git): `unf.py` reads the backup, `reservations.csv`,
  `unreserved_devices.csv`. Secrets (WireGuard private key, Wi-Fi passwords) stay in the `.unf`; never copy them here.

## Order of work

Each phase can be undone on its own. Do phase 4 in daytime with Brad home, not during the light show or bedtime.

### 0. Now
- [x] Garage trunk through a TL-SG108: all VLANs pass (2026-12-27).
- [ ] Overnight soak: Lorex NVR (~40 Mbps constant) plus the light show through it.
- [ ] 2026-12-27 ~20:00: check the WAN lease renewed (`ssh udmp 'ip -4 addr show eth8 | grep valid'`).

### 1. Move the LAN off the UDM's ports (done 2026-12-29)
USW-24-G2 (192.168.10.54) adopted; every LAN cable moved to it and both garage TP-Links are out of the path. The UDM now has two
network cables: port 8 to the USW-24, port 9 to the ISP. Cutover and rollback each move just those two.
USW-24 ports: 1 UDM, 2 Lite 8, 3 Office, 4 Beelink, 5 Main 16 (AP, M1 bench), 6 GX10, 7 Family Room, 8 Basement, 24 Garage.
The controller can take minutes to show a newly used port; check twice before concluding a cable is misplaced.
Never add a second cable between any two boxes (loop). Traffic between networks shares one 1 Gbps link to the gateway.
Backup with the new switch: `/home/pi/backups/unifi/network-20261229-2158.unf`.

### 2. Bench the M1 Plus (2026-12-29)
- [x] Both ports are Intel i226-V. i5-12600H, 16 GB, 512 GB Kingston. LAN = `igc0`, WAN = `igc1` (taped).
- [x] BIOS powers on after AC loss; proven by pulling the plug.
- [x] OPNsense 26.7.11p3 on ZFS, `os-mdns-repeater` and Intel microcode installed. Restore points `fresh-26.7-install`, `updated-26.7.11p3`.
- [x] Bench address 192.168.10.231 on WAN (house LAN), LAN 10.99.0.1. Only the Beelink may reach SSH/web on WAN (rules named `BENCH TEMP`).
      Access: `/home/pi/opnsense-migration/m1.sh 'cmd'` or `m1sh.sh < script` (root's shell is csh); key in `cecret_lake/opnsense/`.
- [ ] Run it overnight under load before trusting it.

### 3. Build the real config
Never edited on the running bench system. `/home/pi/opnsense-migration/stage.sh` clones it into a ZFS boot environment `house-build`
and writes the whole target configuration there with OPNsense's own validated models (`build.php`, `build2.php`, input from
`live_clients.py` and the newest UniFi backup). Going live = activate that boot environment; going back = activate `default`.
Rerun `live_clients.py` and `stage.sh` just before cutover. The bench-only WAN rules are not in it.

Tested 2026-12-29 by booting it in a VNET jail with simulated ISP, main, guest, NoT, IoT and a VPN phone: 60+ allow/block checks,
DNS and NTP redirects, NAT, WireGuard, DHCP reservations and options, mDNS on all networks, all passed; 65,535 TCP ports closed from
the ISP side. Not covered: real switches/VLAN tags, SSH (cannot start in a jail), the phones' real keys, Suricata.
**Trap:** `jail -r` on that jail hung and then took the box off the network. Reboot to clean up, never tear it down.

### 4. Cutover (~1 hour set aside, internet down for minutes if it goes well)
1. Take a fresh UniFi backup if the UDM's controller is working that day (a power cycle usually revives it for a while).
2. Shut the UDM down and unplug it. Two boxes must never both be 192.168.10.1.
3. Move the USW-24 uplink (its port 1) to the M1's LAN port and the ISP cable to its WAN port. Power it on.
4. Run the acceptance tests below.

**Rollback:** power off the M1, move the same two cables back, power on the UDM. Keep the UDM intact until two
clean weeks have passed. If it is not right within an hour, roll back and debug on the bench.

### 5. Controller, same day once routing is stable
Switches and the AP keep working without a controller, but nothing can be changed and presence stays down.
1. Restore the newest backup into the trial container, reattach it to the LAN, create the owner account,
   set `restart: unless-stopped`.
2. Check in the UI that VLANs 20/30/40 and all four Wi-Fi networks are still defined with no UniFi gateway present.
3. Devices report to 192.168.10.1:8080. Move ONE first, the Garage Switch, with `set-inform http://192.168.10.3:8080/inform`
   over SSH. Confirm its VLANs survive (Dig-Octa .30.234 and NVR .40.90 answer), then do the rest, AP last.

### 6. Afterwards
- [ ] Fix everything in "Things that talk to the UDM".
- [ ] After two stable weeks: Suricata, alert-only first (see IPS).
- [ ] Retire the UDM and the `udm-flash-watch` cron.

## Target configuration

### Interfaces
WAN: DHCP, IPv4 only (IPv6 is off today). Clone the UDM's WAN MAC (on its `eth8`) so the ISP is likely to hand out
the same address; the two are never connected at once. LAN: one port, main LAN untagged plus tagged VLANs, as the switches expect now.

| Network | VLAN | Gateway | DHCP range | DNS handed out | NTP |
|---|---|---|---|---|---|
| Main | none | 192.168.10.1/24 | .6–.254 | .217, .187 | default |
| Guest | 20 | 192.168.20.1/24 | .6–.254 | 192.168.10.217 | default |
| NoT | 30 | 192.168.30.1/24 | .6–.254 | 192.168.10.217 | 192.168.10.217 |
| IoT | 40 | 192.168.40.1/24 | .6–.254 | 192.168.10.217 | default |
| WireGuard | tunnel | 192.168.3.1/24 | fixed peers | set in the phones | n/a |

DHCP: Dnsmasq (OPNsense's default for a home this size and what the UDM uses). 24 h leases, domain `localdomain`.
Its DNS side stays off for clients; they use AdGuard. The box itself uses public resolvers so it does not depend on the Beelink.

**Reservations:** 125 (37 main, 4 guest, 45 NoT, 39 IoT), no duplicate addresses or MACs. Four names repeat
(lifx-coffee-corner, taylor-phone, amazon-echo, wyzecam) and need suffixes. Export a blank hosts CSV from the box
to get its exact columns, then convert. Another 47 devices have no reservation and only keep their address by
renewing it (`unreserved_devices.csv`, MACs included). Reserve them all at their current addresses, since a new
router has no memory of them. The ones that would hurt: GX10 192.168.10.187 (backup DNS), speaker-pi .10.140
(snapserver), Jetson .10.197 (Frigate), media .10.150, Lutron .30.204, Tesla Powerwall poller .40.244, and every
UniFi switch and the AP. Refresh both lists just before cutover.

### NAT
Port forwards (destination NAT), TCP+UDP unless noted:
1. NoT, any → not .217, port 53 → 192.168.10.217:53
2. IoT, same. 3. Guest, same.
4. Main, source not .217, → not .217, port 53 → 192.168.10.217:53
5. NoT, UDP 123 → not .217 → 192.168.10.217:123 (chrony)
6. Kitchen Tapo 192.168.40.79, same NTP redirect: it is blocked from the internet and would otherwise lose its clock

Source NAT: on the main interface, main LAN → 192.168.10.217:53 becomes 192.168.10.1. Without it, rule 4's replies
bypass the router and fail. Plus normal WAN NAT for all four networks and 192.168.3.0/24. No WAN port forwards. UPnP stays off.

### Firewall
The backup's 158 policies are 41 distinct rules copied across zones; 33 are on. Rewritten per network, first match wins.
`LOCAL` = 192.168.0.0/16, wider than UniFi's list, which misses the VPN range (so IoT and Guest can reach the phones' tunnel addresses today).

**All VLANs:** allow DHCP and ping to the gateway; block its web page and SSH from Guest, NoT and IoT (UniFi allows this today).

**IoT (40)**
1. Allow → 192.168.10.217 port 53
2. Allow → 192.168.10.77, .217 (Hubitat, Beelink)
3. Allow Chromecast group → main LAN (includes Plex/media)
4. Allow Google Homes → 192.168.10.160 (the basement Chromecast, on main Wi-Fi instead of IoT)
5. Reject Lorex 192.168.40.90 and the kitchen Tapo C210 192.168.40.79 → anything (Lookout and Frigate open the connection to them, so video still works)
6. Block → LOCAL; block port 53/5053 → anywhere; allow the rest (internet)

**NoT (30)**
1. Allow → 192.168.10.77, .217 (covers MQTT, Geiger, Ecowitt, DNS and NTP)
2. Allow Lutron .204, Ecowitt .91, AirGradient .46, MQTT group → 192.168.10.92
3. Block Lutron .204 → LOCAL, then allow it → internet. Brad: the Lutron app fails with internet blocked, automations do not need it
4. Block everything else, internet included

**Guest (20)**
1. Allow → 192.168.10.217 port 53
2. Allow → Chromecast and Google Home groups
3. Allow → Lookout only: 192.168.10.49 TCP 8805 (page, PIN protected) and TCP+UDP 8555 (video). Nanny phones use the same rule
   Added 2026-12-31: allow → 192.168.10.217 TCP 8443 ("Guest: nanny W-4 form", sequence 165). Caddy serves only the payroll app's W-4 pages on that port
4. Block → LOCAL; block port 53/5053 → anywhere; allow the rest

**Main:** block Roborock .72, Snoo .124 → LOCAL;
block Family Room TV .176 → anywhere (Brad: no smart-TV tracking, the Shield does the viewing);
allow everything else. Keep the TV blocked as a client in UniFi too.
**WireGuard:** allow to anywhere.
**WAN in:** UDP 51870 only.

Dropped: rules between devices on the same network (Echo to Echo, Fire TV to Fire TV), which never cross the router;
the eight disabled rules; the old PiVPN rule; the Tesla USB install rule (.165 can still reach the Beelink);
guest access to the Beelink and NodeRed Pi; retired hosts .250, .23 and Hubitat .78 (retired).
Log every block. That is the visibility UniFi lacked.

### WireGuard
Instance: UDP 51870, 192.168.3.1/24, the UDM's existing private key read from the backup at build time. Peers keep
their public keys: Pixel .3.2, Adrienne's phone .3.3, Brad's iPad .3.4, Adrienne's iPad .3.6. Phones need no edits:
they dial the DuckDNS name, which Node-RED on the Beelink updates. Assign the tunnel as an interface so outbound NAT
is created automatically, and add the MSS clamp from OPNsense's guide. The phones are full-tunnel and always on, even at home,
so test on Wi-Fi and cellular. If the public IP changed, toggle the tunnel once per phone.

### Casting and discovery
`os-mdns-repeater` on Main, Guest, NoT and IoT, matching UniFi's "all networks". Its limit is five interfaces.

### IPS
UniFi has it blocking on all four networks. Start without it: one report describes this CPU locking up with IPS on.
After two stable weeks, alert-only on the parent LAN interface with hardware offloads disabled, then block selected
categories. Exempt phone uploads to the Beelink, which UniFi used to block.

## Acceptance tests

- [ ] Internet from main, guest and IoT; none from an ordinary NoT device
- [ ] `ping` sweep matches the list taken before cutover (~99 devices)
- [ ] A lookup sent to 192.0.2.53 gets an answer from main, NoT, IoT and guest (proves the DNS redirect); AdGuard shows it
- [ ] Beelink itself can reach the internet and AdGuard resolves with the box freshly booted
- [ ] NoT clock sync reaches chrony
- [ ] IoT device cannot open a main-LAN host, the gateway page, or a phone's 192.168.3.x address
- [ ] Phones: WireGuard on Wi-Fi and on cellular, internet and home services
- [ ] Cast from a phone on main and on guest; a Google Home speaker answers
- [ ] Hubitat, Lutron, Zigbee, MQTT, Voice PE units, WLED light show, every Lorex camera in Lookout and Frigate
- [ ] Pushover arrives; Tailscale Funnel pages load; Strava webhook and Tesla bridge work
- [ ] Pull the M1's plug: it returns alone and everything reconnects

## Things that talk to the UDM

| What | Change |
|---|---|
| Kitchen camera (G3 Instant, 192.168.30.47) | Dies with Protect. Replacement bought 2026-12-29: Tapo C210, 192.168.40.79 (IoT Wi-Fi, 28:91:04:32:24:c6), local RTSP `stream1` 2304x1296 / `stream2` 1280x720, login in `cecret_lake/lookout/tapo_kitchen`. Reserved and blocked from the internet on the UDM. Lookout still to be pointed at it. |
| Home Assistant `unifi` | Point at 192.168.10.3 with a local account. Its trackers feed the Node-RED "Unifi Presence" flow. |
| Home Assistant `unifiprotect` | Remove with the UDM. |
| `tools/unifi_api.py`, `chrony/`, `adguard/udmp-dns/` | Repoint the first; the other two are UDM-only history. |
| Homepage link, `scripts/ping_check.sh` | Address unchanged; the link now opens OPNsense. |
| Dhcp/ARP lookups over `ssh udmp` | Replace with the OPNsense API. |

**Presence has been broken since 2026-11-16:** both phone trackers are `unavailable`, and `brad_presence` and
`adrienne_presence` have read off since then. Fixing it will wake up away automations that have been quiet for six weeks
(arm away, lights out, vacuum). Review "Away Presence" before repointing the integration.

## Ongoing care
- Config export to the Beelink nightly, plus one after each change. ZFS snapshot before each update.
- Minor updates on a schedule; major versions by hand, a few weeks after release.
- Claude's update review gets a read-only API key: it advises, it does not change the firewall.
- Uptime alert through Pushover, noting that a dead gateway can only be reported once it is back.

## Decided by Brad 2026-12-27
Lutron keeps internet but nothing local beyond its rules; Tesla USB rule dropped; guests get DNS, casting and
Lookout only; Family Room TV fully blocked; Hubitat .78 retired; kitchen camera must be Wi-Fi, cheap and not cloud based.

192.168.10.160 is the basement Chromecast (14:ae:85:70:62:d8); it also has a reservation at .40.160.

## Found after the swap (2026-12-30)
- The weather station (b4:e6:2d:75:56:f9) lives on Main, but its reservation was for IoT, so it was given the laptop's old address and looped on DHCP. Now 192.168.10.210.
  The new box does not know old leases and the ping check is off; the other addresses showed no conflict.
- WireGuard at home (2026-12-31): when the gateway started a conversation with an idle phone it used 192.168.10.1 instead of the public address, and WireGuard clients adopt the last address they hear from. Two LAN rules fix it and belong together:
  source NAT (`lanip` UDP 51870 to `lan` -> `wanip`, static port) and a quick outbound pass (`wanip` UDP 51870 to `lan`). Without the second, OPNsense's built-in "force gw" rule sends those packets out the WAN.
- Tailscale (2026-12-31): OPNsense gave every destination a different outside port, so remote devices could not find us and fell back to relays (Dad's N100, Tom's MacBook to tank). Two WAN source NAT rules (`endpoint-independent`, UDP source port 41641, one each for .217 and .33) keep one outside port per machine.
  Not a port forward: knocks on those ports from an uncontacted source port are still dropped (tested from the N100). After a change, Tailscale needs 1-2 min to find its new port.
- Cleanup (2026-12-31): 45 reservations of devices Brad no longer owns removed (Wyze, most LIFX, old Echoes and Google Homes, Amcrest, SmartThings, Hubitat 2/3, main IotaWatt, Snoo, G3 Instant, ...), with their entries in H_CHROMECAST, H_GOOGLEHOME, H_NO_LOCAL and 15 AdGuard clients.
  Before: `/home/pi/opnsense-migration/house-config-live-20261231b.xml` and `/home/pi/backups/adguard-clients-20261231.json`. Home Assistant and Node-RED were not touched.
- Beelink control pages closed to smart-home devices (2026-12-31, stopgap): port alias `H_BEELINK_ADMIN` (SSH, AdGuard, Node-RED, Home Agent, Z-Wave/Zigbee/ESPHome/Homebridge pages, databases, Grafana, personal apps) blocked and logged from NoT (seq 234) and IoT (345); only the Ecowitt .30.91 may use 1880 (232).
- 2026-12-31: removed "NoT: NodeRed Pi" (`H_NOT_TO_NR` → .92, never matched); the unused Node-RED on the kitchen display is disabled. The alias remains, unused. Config copy: `/home/pi/opnsense-migration/house-config-live-20261231f.xml`.
  Tested from the Powerwall Pi. To be replaced about 2027-01-07 by an allow list, built from `tools/iot-usage/record.py report`. A new admin page on the beelink must be added to the alias until then.
