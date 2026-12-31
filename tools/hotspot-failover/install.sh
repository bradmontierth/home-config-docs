#!/bin/bash
# sudo bash install.sh   (undo: sudo bash install.sh remove)
set -u; [ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
D=$(cd "$(dirname "$0")" && pwd); S=/home/pi/cecret_lake/beelink_hotspot; DROP=/etc/systemd/network/10-netplan-enp1s0.network.d
undo_ip(){ rm -f $DROP/static.conf; networkctl reload; networkctl reconfigure enp1s0; }
if [ "${1:-}" = remove ]; then systemctl disable --now hotspot-failover; rm -f /etc/systemd/system/hotspot-failover.service /usr/local/sbin/hotspot-failover.sh /etc/wpa_supplicant/hotspot.conf /etc/systemd/network/20-hotspot.network; undo_ip; systemctl daemon-reload; echo REMOVED; exit; fi
getv(){ sed -n "s/^$1=//p" "$S" | head -1; }
SSID=$(getv HOTSPOT_NAME); PW=$(getv HOTSPOT_PASSWORD); [ -n "$SSID" ] && [ ${#PW} -ge 8 ] || { echo "hotspot name/password missing in $S"; exit 1; }
hex=$(printf %s "$SSID" | od -An -tx1 | tr -d ' \n')
umask 077; mkdir -p /etc/wpa_supplicant
printf 'country=US\nnetwork={\n  ssid=%s\n  scan_ssid=1\n  psk="%s"\n  key_mgmt=WPA-PSK WPA-PSK-SHA256 SAE\n  ieee80211w=1\n}\n' "$hex" "$PW" > /etc/wpa_supplicant/hotspot.conf
umask 022
cat > /etc/systemd/network/20-hotspot.network <<N
[Match]
Name=wlo1
[Link]
RequiredForOnline=no
[Network]
DHCP=ipv4
LinkLocalAddressing=no
IPv6AcceptRA=no
[DHCPv4]
RouteMetric=50
UseDNS=no
N
install -m 755 -o root -g root $D/hotspot-failover.sh /usr/local/sbin/hotspot-failover.sh
cat > /etc/systemd/system/hotspot-failover.service <<U
[Unit]
Description=Join Brad's phone hotspot when the house internet is out
After=systemd-networkd.service
[Service]
ExecStart=/usr/local/sbin/hotspot-failover.sh
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
U
mkdir -p $DROP; printf '[Network]\nDHCP=no\nAddress=192.168.10.217/24\nDNS=192.168.10.217\nDNS=192.168.10.187\nDomains=localdomain\n[Route]\nGateway=192.168.10.1\nMetric=100\n' > $DROP/static.conf; chmod 644 $DROP/static.conf
networkctl reload; networkctl reconfigure enp1s0; ok=0
for i in $(seq 1 15); do sleep 2; ip -4 addr show enp1s0 | grep -q '192.168.10.217/24' && ping -c1 -W1 192.168.10.1 >/dev/null && ping -c1 -W2 1.1.1.1 >/dev/null && { ok=1; break; }; done
[ $ok = 1 ] && echo "fixed address OK" || { undo_ip; echo "fixed address did not work: put back the old setting"; }
systemctl daemon-reload; systemctl enable hotspot-failover >/dev/null 2>&1; systemctl restart hotspot-failover; systemctl is-active hotspot-failover
echo "DONE - tell Claude"
