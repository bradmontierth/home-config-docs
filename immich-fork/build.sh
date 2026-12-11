#!/usr/bin/env bash
# Build the Immich Android fork APK in a resource-capped container.
#   ./build.sh            -> APK at /home/pi/immich-fork/mobile/build/app/outputs/flutter-apk/app-release.apk
# Source checkout: /home/pi/immich-fork (branch fork/exit-idle-background-process)
set -euo pipefail
KIT=$(cd "$(dirname "$0")" && pwd)
SRC=/home/pi/immich-fork
docker build -t immich-fork-build "$KIT"
docker volume inspect immich-fork-cache >/dev/null 2>&1 || {
  docker volume create immich-fork-cache >/dev/null
  docker run --rm -u 0 -v immich-fork-cache:/cache immich-fork-build chown 1000:1000 /cache
}
LOG=/home/pi/immich-fork-build/build-$(date +%Y%m%d-%H%M%S).log
mkdir -p "$(dirname "$LOG")"
echo "log: $LOG"
docker run --rm --name immich-fork-build \
  --cpus=2 --cpu-shares=256 --memory=10g --memory-swap=10g \
  -v "$SRC":/src \
  -v immich-fork-cache:/cache \
  -v "$KIT":/kit:ro \
  -v /home/pi/cecret_lake/immich_fork:/secrets:ro \
  -v /home/pi/home_config/home-agent-android/.android-sdk/cmdline-tools:/seed/cmdline-tools:ro \
  immich-fork-build bash /kit/container-build.sh 2>&1 | tee "$LOG"
