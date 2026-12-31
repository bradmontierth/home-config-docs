#!/bin/sh
# Lives on the gateway as /usr/local/etc/rc.syshook.d/start/96-update-guard. If an update is pending and nobody confirms it
# within the time limit, go back to the boot environment made just before it. That copy has no "pending" file, so it cannot loop.
# "arm" = started by gw_update.py before the update (limit from the pending file). No argument = started at boot (10 min).
P=/root/update-guard/pending
[ -s $P ] || exit 0
read BE FIRST < $P
case "$1" in
arm) /usr/sbin/daemon -f /bin/sh "$0" wait $FIRST; exit 0;;
wait) sleep $2;;
*) /usr/sbin/daemon -f /bin/sh "$0" wait 600; exit 0;;
esac
[ -s $P ] || exit 0
[ "$(cut -d' ' -f1 $P)" = "$BE" ] || exit 0
logger -t update-guard "update not confirmed, returning to $BE"
bectl activate "$BE" && /sbin/shutdown -r now
