#!/bin/bash
# Pushover alert when the UDM Pro's internal boot flash stops working.
# On 2026-12-25 the flash died and the UDM kept routing from RAM for 37 h before
# the WAN dropped; this catches that window while the internet still works.
# Cron on the Beelink every 5 min. Test: DRY_RUN=1 STATE=/tmp/s LOG=/tmp/l PROBE='...'
set -u
DIR=/home/pi/home_config/udm-flash-watch
HOST=${HOST:-udmp}
IP=${IP:-192.168.10.1}
STATE=${STATE:-$DIR/state}
LOG=${LOG:-$DIR/watch.log}
REMIND_S=43200
ENV=/home/pi/cecret_lake/pushover/.env

exec 9>"${STATE}.lock"; flock -n 9 || exit 0

envval() { sed -n "s/^$1=//p" "$ENV" | tail -1 | tr -d '"'"'"'\r'; }

# Returns non-zero unless Pushover accepted it, so a failed send is retried next run.
pushover() {
  if [ -n "${DRY_RUN:-}" ]; then echo "PUSH: $1 | $2"; return "${DRY_RC:-0}"; fi
  local device; device=$(envval PUSHOVER_DEVICE)
  [ -n "$device" ] || echo "$(date -Is) WARN PUSHOVER_DEVICE unset, broadcasting" >> "$LOG"
  curl -sf -m 20 https://api.pushover.net/1/messages.json \
    --form-string "token=$(envval PUSHOVER_API)" \
    --form-string "user=$(envval PUSHOVER_USER)" \
    ${device:+--form-string "device=$device"} \
    --form-string "title=$1" --form-string "message=$2" >/dev/null
}

# Synced 4 KB write on each flash partition, one uncached read, kernel error count.
DEFAULT_PROBE='s=$(date +%s)
for d in /var/log /data /persistent; do
  f=$d/.flash_watch_probe
  dd if=/dev/zero of=$f bs=4k count=1 conv=fsync 2>/dev/null || { echo "FAIL write $d"; exit; }
  rm -f $f
done
dd if=/dev/boot of=/dev/null bs=1M count=1 iflag=direct 2>/dev/null || { echo "FAIL raw read"; exit; }
n=$(dmesg | grep -cE "SQUASHFS error|I/O error|EXT4-fs error|Remounting filesystem read-only")
[ "$n" -eq 0 ] || { echo "FAIL $n kernel storage errors"; exit; }
echo "OK $(( $(date +%s) - s ))"'

out=$(timeout -k 5 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "${PROBE:-$DEFAULT_PROBE}" 2>/dev/null | tail -1)

need=2
case "$out" in
  OK*)   status=ok;  detail="probe took ${out#OK }s" ;;
  FAIL*) status=bad; detail="storage check failed: ${out#FAIL }" ;;
  *) if ping -c 3 -W 2 -q "$IP" >/dev/null 2>&1; then
       # Answers ping but cannot run a command: what a dead flash looks like.
       # 3 runs, because a firmware update passes through this briefly.
       status=bad; need=3; detail="it answers ping but SSH or the storage check hangs"
     else
       # Fully off or rebooting. No internet then either, so only log it.
       echo "$(date -Is) UNREACHABLE" >> "$LOG"; exit 0
     fi ;;
esac

# state: ok|bad|alerted  fails  since  last_push
{ read -r prev fails since last < "$STATE"; } 2>/dev/null || { prev=ok; fails=0; since=0; last=0; }
now=$(date +%s)

if [ "$status" = ok ]; then
  secs=${out#OK }
  [ "$secs" -lt 15 ] || echo "$(date -Is) SLOW $detail" >> "$LOG"
  if [ "$prev" = alerted ]; then
    pushover "UDM flash is responding again" "Storage check passes ($detail). Bad for about $(( (now - since) / 60 )) min." || exit 0
    echo "$(date -Is) RECOVERED $detail" >> "$LOG"
  fi
  echo "ok 0 0 0" > "$STATE"
  exit 0
fi

fails=$((fails + 1))
[ "$since" -gt 0 ] || since=$now
echo "$(date -Is) BAD($fails) $detail" >> "$LOG"
if [ "$fails" -ge "$need" ] && [ $((now - last)) -ge "$REMIND_S" ]; then
  if pushover "UDM internal flash is failing" "$detail. Internet may keep working for a day or so, then drop. Power cycle the UDM at a good time: pull the plug, a normal restart may hang."; then
    prev=alerted; last=$now
  fi
fi
[ "$prev" = alerted ] || prev=bad
echo "$prev $fails $since $last" > "$STATE"
