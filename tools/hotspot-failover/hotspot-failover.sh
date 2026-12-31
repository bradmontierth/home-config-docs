#!/bin/bash
# Root service. When the house internet is out ~1 min, join Brad's phone hotspot on wlo1; leave once the house internet is back.
# Test without an outage: touch /home/pi/.hotspot-test (remove it to end the test).
CONF=/etc/wpa_supplicant/hotspot.conf; W=wlo1; L=enp1s0; PID=/run/hotspot-wpa.pid; bad=0; good=0; on=0
log(){ logger -t hotspot-failover "$*"; }
home_ok(){ [ -e /home/pi/.hotspot-test ] && return 1; ping -I $L -c1 -W2 1.1.1.1 >/dev/null 2>&1 || ping -I $L -c1 -W2 8.8.8.8 >/dev/null 2>&1; }
up(){ rfkill unblock wifi 2>/dev/null; ip link set $W up; wpa_supplicant -B -i $W -c $CONF -P $PID >/dev/null 2>&1; networkctl reconfigure $W 2>/dev/null; on=1; log "house internet out: looking for the hotspot"; }
down(){ [ -f $PID ] && kill "$(cat $PID)" 2>/dev/null; rm -f $PID; ip addr flush dev $W; ip link set $W down; on=0; log "house internet back: hotspot off"; }
trap 'down; exit 0' TERM INT
while :; do
  if home_ok; then good=$((good+1)); bad=0; else bad=$((bad+1)); good=0; fi
  [ $on = 0 ] && [ $bad -ge 4 ] && up
  [ $on = 1 ] && [ $good -ge 4 ] && down
  sleep 12
done
