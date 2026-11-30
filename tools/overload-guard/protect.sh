#!/bin/sh
# Layer 1: give critical containers cpu.weight 1000 vs the default 100 (10x),
# so under contention the kernel schedules them first. Persists across restarts
# of the container, NOT across `docker compose up` recreation -> re-run after a
# recreate (idempotent). Keep the list in sync with PROTECTED in guard.py.
for c in homeassistant node-red-container-main adguardhome mosquitto zigbee2mqtt \
         zwave-js-ui caseta2mqtt homebridge-homebridge-1 claire-voice-bridge \
         simon-voice-bridge master-echo-dot-bridge voice-orchestrator snapserver \
         music-assistant-server tts-router-wyoming_openai-1 tts_router_new-wyoming_openai-1; do
  docker update --cpu-shares 26214 "$c" >/dev/null && echo "ok $c" || echo "FAILED $c"
done
