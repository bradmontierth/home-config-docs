#!/bin/bash
# Tank-side beelink watcher (user timer overload-watch.timer, every 2 min).
# Checks the beelink's critical services FROM tank, plus the guard status over
# SSH. If something critical is down twice in a row (or the guard has been hot
# for 10+ min) it launches a Claude session here on tank that SSHes in, finds
# the cause and fixes it within the limits in prompt.md. Deployed copy lives in
# ~/overload-watch on tank; source: home_config/tools/overload-guard/tank.
set -u
B=192.168.10.217
IFACE=enp0s31f6
D=$HOME/overload-watch
mkdir -p "$D/reports" "$D/state"
SSH=(ssh -i "$HOME/.ssh/id_ed25519_beelink_watch" -o BatchMode=yes -o ConnectTimeout=15 pi@$B)
log() { echo "$(date '+%F %T') $*" >> "$D/watch.log"; }

fails=()
dig +time=4 +tries=2 @$B example.com A +short | grep -q '^[0-9]' || fails+=(dns)
code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' http://$B:8123/api/); [[ $code =~ ^(200|401)$ ]] || fails+=("ha($code)")
code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' http://$B:1880/); [[ $code =~ ^[23] ]] || fails+=("node-red($code)")
nc -z -w 6 $B 1883 >/dev/null 2>&1 || fails+=(mqtt)
for p in 8793:simon 8795:claire 8796:master; do
  curl -s -m 10 -o /dev/null "http://$B:${p%%:*}/health" || fails+=("bridge-${p##*:}")
done
status=$(timeout 60 "${SSH[@]}" 'cat /proc/loadavg; cat /run/overload-guard/status.json 2>/dev/null || echo "{}"' 2>/dev/null) || { fails+=(ssh); status=""; }
hot_for=$(echo "$status" | tail -1 | python3 -c 'import json,sys
try: print(int(json.load(sys.stdin).get("hot_for_s",0)))
except Exception: print(0)')
load=$(echo "$status" | head -1 | cut -d' ' -f1-3)

# DNS fallback so tank (and this Claude) can still reach the internet while
# beelink AdGuard is down. Runtime only; reverted once AdGuard answers again.
if [[ " ${fails[*]} " == *" dns "* ]]; then
  [[ -f $D/state/dns_fallback ]] || { sudo -n resolvectl dns $IFACE $B 1.1.1.1 && touch "$D/state/dns_fallback" && log "dns fallback 1.1.1.1 added"; }
elif [[ -f $D/state/dns_fallback ]]; then
  sudo -n resolvectl dns $IFACE $B && rm -f "$D/state/dns_fallback" && log "dns fallback removed"
fi

problem=""
if (( ${#fails[@]} )); then
  if [[ -f $D/state/failed_last ]]; then problem="down twice in a row: ${fails[*]}"; fi
  echo "${fails[*]}" > "$D/state/failed_last"
else
  rm -f "$D/state/failed_last"
fi
(( hot_for >= 600 )) && problem="${problem:+$problem; }guard reports overload for ${hot_for}s"
# WATCH_TEST=1 ./watch.sh = full dry run (Claude told to take NO action)
[[ -n ${WATCH_TEST:-} ]] && { problem="TEST RUN - nothing is wrong. Verify access and evidence paths only; take NO action; Pushover title must start with TEST"; rm -f "$D/state/last_run"; }
[[ -z $problem ]] && { [[ -n ${fails[*]} ]] && log "first failure: ${fails[*]} load=$load"; exit 0; }

# One Claude run at a time, and at most one per 45 min.
if [[ -f $D/state/last_run ]] && (( $(date +%s) - $(cat "$D/state/last_run") < 2700 )); then
  log "problem but in cooldown: $problem load=$load"; exit 0
fi
exec 9>"$D/state/lock"; flock -n 9 || { log "claude already running"; exit 0; }
date +%s > "$D/state/last_run"
ts=$(date +%Y%m%d-%H%M)
log "TRIGGER $problem load=$load -> claude (report $ts)"
"$D/notify.sh" "Beelink problem - Claude on it" "$problem. Load ${load:-unknown}. Report: tank:$D/reports/$ts.md"
prompt="$(cat "$D/prompt.md")

## Live trigger ($(date '+%F %T'))
Problem: $problem
Beelink load (1/5/15): ${load:-ssh failed}
Guard status: $(echo "$status" | tail -1)
Write your report to: $D/reports/$ts.md"
# Claude runs as user brad: that's the logged-in Claude account on tank (pi's
# login expired). brad has its own copy of the beelink key in /home/brad/.ssh.
cd "$D" && timeout 45m sudo -n -u brad -H /home/brad/.local/bin/claude -p "$prompt" \
  --dangerously-skip-permissions --model opus > "$D/reports/$ts.log" 2>&1
log "claude exit $? ($ts)"
