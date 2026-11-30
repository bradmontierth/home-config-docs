#!/bin/bash
# Backup AdGuard on the GX10 (192.168.10.187:53), a config-file replica of the beelink's.
# Runs from the user timer adguard-replica-sync.timer every 15 min (also: first-time setup).
# Pulls the beelink's AdGuardHome.yaml over SSH; if it changed since the last pull, copies it
# into the replica container and restarts it. Compares against the last PULLED copy, not the
# replica's live file (AdGuard rewrites its own yaml on start). If the beelink is unreachable,
# the replica keeps running on its last config. Source: home_config/tools/adguard-replica.
set -euo pipefail
D=$HOME/adguard-replica; mkdir -p "$D/work" "$D/conf"
IMAGE=adguard/adguardhome:v0.107.55     # keep equal to the beelink's version
IP=192.168.10.187
new=$(mktemp)
trap 'rm -f "$new"' EXIT
if ! timeout 60 ssh -i ~/.ssh/id_ed25519_beelink_watch -o BatchMode=yes -o ConnectTimeout=15 pi@192.168.10.217 \
     'docker exec adguardhome cat /opt/adguardhome/conf/AdGuardHome.yaml' > "$new" || ! grep -q '^dns:' "$new"; then
  echo "$(date '+%F %T') pull failed; replica keeps its last config"; exit 0
fi
if ! docker inspect adguard-replica >/dev/null 2>&1; then
  docker create --name adguard-replica --restart unless-stopped \
    -p $IP:53:53/udp -p $IP:53:53/tcp -p 127.0.0.1:3081:81/tcp \
    -v "$D/conf":/opt/adguardhome/conf -v "$D/work":/opt/adguardhome/work "$IMAGE" >/dev/null
  rm -f "$D/source.yaml"
fi
if ! cmp -s "$new" "$D/source.yaml" 2>/dev/null; then
  docker cp "$new" adguard-replica:/opt/adguardhome/conf/AdGuardHome.yaml
  cp "$new" "$D/source.yaml"; chmod 600 "$D/source.yaml"
  docker restart adguard-replica >/dev/null 2>&1 || docker start adguard-replica >/dev/null
  echo "$(date '+%F %T') config updated, replica restarted"
fi
docker start adguard-replica >/dev/null 2>&1 || true
