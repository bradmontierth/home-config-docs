# Lost MQTT entities ("this entity is no longer available")
Home Assistant learns MQTT sensors from retained `homeassistant/.../config` messages. The beelink's Mosquitto kept those only in memory,
so the 2026-12-30 restart lost every definition that is not sent again. Saving to disk is on since that night (`/home/pi/mosquitto/data/mosquitto.db`, every 5 min). Many Node-RED tabs send theirs once, behind a `config t/f` global flag.

**Do not delete the entities.** Republish the same topic and `unique_id`: they return under the same entity ID. "_2" copies come from a changed `unique_id`.
`restored-20261230.json` holds 190 definitions rebuilt that night. Republish: `python3 restore.py` (safe to repeat).
