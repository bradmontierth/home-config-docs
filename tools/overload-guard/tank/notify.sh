#!/bin/bash
# notify.sh "title" "message" - Pushover from tank (creds: ~/cecret_lake/pushover/.env).
set -a; . "/home/pi/cecret_lake/pushover/.env"; set +a
args=(--form-string "token=$PUSHOVER_API" --form-string "user=$PUSHOVER_USER" --form-string "title=$1" --form-string "message=${2:0:1000}")
[[ -n ${PUSHOVER_DEVICE:-} ]] && args+=(--form-string "device=$PUSHOVER_DEVICE")
curl -sS -m 20 "${args[@]}" https://api.pushover.net/1/messages.json >/dev/null
