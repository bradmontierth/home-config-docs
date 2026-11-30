#!/bin/bash
# notify.sh "title" "message" - Pushover from tank (creds: ~/cecret_lake/pushover/.env).
set -a; . "/home/pi/cecret_lake/pushover/.env"; set +a
args=(--form-string "token=$PUSHOVER_API" --form-string "user=$PUSHOVER_USER" --form-string "title=$1" --form-string "message=${2:0:1000}")
[[ -n ${PUSHOVER_DEVICE:-} ]] && args+=(--form-string "device=$PUSHOVER_DEVICE")
url=https://api.pushover.net/1/messages.json
# Plain DNS fails when beelink AdGuard is down (UDM redirects port 53 to it): fall back to DoH.
curl -sS -m 20 "${args[@]}" "$url" >/dev/null 2>&1 || curl -sS -m 20 --doh-url https://1.1.1.1/dns-query "${args[@]}" "$url" >/dev/null
