# Frigate Jetson Operations Guide

Last updated: 2026-06-08

## Summary

Frigate now runs on the Jetson host as the primary event, detection, and alert engine. Blue Iris should remain the stable stream/recording hub for client viewing and long-term camera recording.

The old mini PC Frigate instance at `192.168.10.250` is legacy/parallel infrastructure and should not be assumed to be the production target after Jetson cutover work.

## Hosts

Primary Frigate host:

```text
Hostname: pi-desktop
IP: 192.168.10.197
SSH: ssh jetson-tts
Frigate UI: https://192.168.10.197:8971/
Working directory: /home/pi/frigate
Compose file: /home/pi/frigate/docker-compose.yml
Config file: /home/pi/frigate/config/config.yml
Media directory: /home/pi/frigate/media
```

Node-RED doorbell snapshot/API fetches use the direct local automation API port:

```text
http://192.168.10.197:5000
```

Port `8971` is the HTTPS/auth UI port. Port `5000` is published on the LAN for local automation calls.

Legacy Frigate host:

```text
Host alias: old-mini
IP: 192.168.10.250
Purpose: previous Frigate instance / comparison fallback
```

Documentation repo:

```text
Host: beelink
Guide path: ~/home_config/frigate-guide.md
```

## Container

The Jetson instance runs in Docker Compose:

```bash
cd /home/pi/frigate
docker compose ps
docker compose restart frigate
docker logs --since 10m frigate
docker stats --no-stream frigate
```

Image:

```text
ghcr.io/blakeblackshear/frigate:stable-tensorrt-jp6@sha256:46d842ae1716125962a5a6a05eab6703a02a512c63eac7ac182f346f7f62fe17
```

Important Compose settings:

```text
runtime: nvidia
shm_size: 512mb
/tmp/cache: tmpfs, 1 GB
ports: 8971, 5000, 8554, 8555 tcp/udp
```

## Intended Architecture

Use Frigate for:

```text
object detection
events
snapshots
Home Assistant triggers
phone/LLM alert inputs
```

Use Blue Iris for:

```text
serving streams to clients
long-term recording
high-volume camera viewing
```

Do not try to turn the Jetson Frigate instance into the main recorder for every camera unless dedicated media storage is added and the NVR/session limits are revisited.

## Camera sources come from the Optiplex (since 2026-10-06)

Frigate no longer connects to any camera. Every source in the go2rtc section is
`rtsp://lookout:{FRIGATE_LOOKOUT_RTSP_PASSWORD}@192.168.10.49:8554/<same name>`:
the Optiplex (Lookout's go2rtc, repo `/home/pi/lookout`, `go2rtc/sources-cameras.yaml`)
is the one machine that opens each camera/NVR stream, and Frigate, Lookout's recorder
and the kitchen display all read from it. The password is in Frigate's `.env`
(`FRIGATE_LOOKOUT_RTSP_PASSWORD`, copy of `cecret_lake/lookout/rtsp.env` on the Beelink);
`FRIGATE_CAMERA_PASSWORD` is now unused by the config but kept. If the Optiplex is down,
Frigate has no video. Rollback (cameras direct again): restore
`config/config.yml.bak-lookout-hub-*` and `docker compose up -d --force-recreate frigate`.
The NVR carries 16 sessions this way (8 sub for Frigate, 8 main for Lookout) with no 503s.

## Kitchen Display Restreams

**Moved to the Optiplex 2026-10-06:** the three `*_kitchen_display` streams were
removed from this config (backup `config.yml.bak-kitchen-display-move-*`); the display
helper now reads them from the Optiplex (Quick Sync, 1440 wide, real 15 fps). The
history below explains why they exist.


The go2rtc section defines three `*_kitchen_display` streams
(`simon_kitchen_display`, `claire_kitchen_display`, `doorbell_kitchen_display`)
added 2026-07-04. They are on-demand ffmpeg transcodes (1440-wide h264) of the
camera record streams, consumed over RTSP :8554 by the kitchen display VLC
helper (see `kitchen-dashboard-display-guide.md`). Do not remove them; they
cost nothing while no viewer is connected. They replaced the Blue Iris HTTP
endpoints because those accumulated permanent lag after network stalls.

**Simon is different (2026-08-29).** Simon's camera is the 4K Reolink and its
main stream is **H.265 3840x2160 @ 15 fps (~6.5 Mbit/s)**; Claire's is H.264
2560x1920 @ 15 fps. The plain `ffmpeg:simon_cam_record#video=h264#width=1440`
source ran a *software* HEVC 4K decode + libx264 encode that measured ~1.3x
realtime on an idle box and 0.7x with the Jetson at its usual load 6-8 on 6
cores. go2rtc drops RTP packets to any consumer that can't keep up — here the
consumer was the transcoder's own decoder — so the HEVC decoder lost
reference frames (`Could not find ref with POC n`) and the smeared/partial
frames were encoded into the h264 the display shows. That was the "artifacts,
glitching, partial picture" on the kitchen display; Claire never showed it
because 2560x1920 H.264 decodes fast enough. It also duplicated the 15 fps
source to 25 fps (judder + 40% wasted encode + Pi decode).

Fix: `simon_kitchen_display` is now an `exec:` source that decodes on NVDEC
(`-c:v hevc_nvmpi -resize 1440x810`, the same decoder Frigate's own
`preset-jetson-h264` uses) and encodes with the same libx264 settings, with
`-fps_mode passthrough` so it outputs the camera's real 15 fps. Measured:
35% of one core (was 92-106%), 301 frames/20 s, ~2.3 Mbit/s, 0 decode errors,
Jetson load dropped ~2. Two Frigate-specific gotchas when editing it:

- Frigate runs Python `str.format()` over the go2rtc section (for
  `{FRIGATE_CAMERA_PASSWORD}`), so go2rtc's `{output}` placeholder must be
  written `{{output}}` in `config.yml` or go2rtc dies at start with
  `Invalid substitution found` (every Frigate camera then loses its
  restream — detection stops).
- Frigate 0.17 refuses `exec:`/`echo:`/`expr:` sources unless the container
  has `GO2RTC_ALLOW_ARBITRARY_EXEC=true`; it silently *removes the stream*
  (VLC gets 404). That env var is set in `docker-compose.yml` `environment:`
  (not `.env`). The go2rtc HTTP API also refuses `exec:` (400), so live
  testing was done by publishing a manual ffmpeg into a placeholder stream
  (`-f rtsp rtsp://127.0.0.1:8554/<name>`).

The Orin Nano has NVDEC but **no NVENC**, so the encode stays libx264
(`h264_nvmpi` is listed but has no hardware behind it). Later the same day
`claire_kitchen_display` got the identical treatment (`-c:v h264_nvmpi
-resize 1440x1080`, 50% of a core instead of ~106%, verified under night-IR
with 0 decode errors). Backups of the pre-change files:
`config.yml.bak-simon-hw-20260829`, `config.yml.bak-claire-hw-20260829`,
`docker-compose.yml.bak-exec-env-20260829`.

**Lag-accumulation check (2026-08-29, Simon exec source, real display VLC):**
7-minute run with a wall-clock-stamped reference capture on the Beelink and
`grim` screenshots of the kitchen screen, ceiling-light flashes at +1 min and
+6 min, and a 30 s nftables block of the display Pi's RTSP at +2 min. Results:
reference delivered 6,266 frames in 418 s = 14.99 fps (a 15 fps camera), i.e.
the producer never fell behind; the screen trailed the reference by 0.46 s
before the block and 0.63 s two and a half minutes after it (VLC kept the same
TCP session through the block — `etime` unchanged — go2rtc dropped the
backlog and VLC resumed at the live edge). End-to-end camera→screen was ~1–2 s
including the dimmer's own ramp. No accumulation, unlike the old Blue Iris
MJPEG/`temp.ts` endpoints. Test script pattern: `-use_wallclock_as_timestamps 1
-copyts -f matroska` + `timeout -s INT` (do not use `-t`, it exits after one
frame with copyts) and `signalstats` YAVG per frame; the Reolink auto-exposure
smears light edges over several seconds, so use the sharp AE-compensated dip
after light-OFF as the edge, not the ON ramp.

## MQTT

MQTT is enabled against the Home Assistant broker:

```yaml
mqtt:
  enabled: true
  host: 192.168.10.217
  client_id: frigate-jetson
  topic_prefix: frigate_jetson
```

The unique `client_id` and `topic_prefix` are intentional. The legacy mini PC uses the default `frigate` identity, and using the same client ID caused broker disconnects while both instances were running.

For Home Assistant migration, update integrations/automations to consume `frigate_jetson/...` topics before retiring the old mini PC topics.

## Node-RED Alert Automation

Node-RED consumes Jetson object events from:

```text
frigate_jetson/events/#
```

The Blue Iris alert webhooks and legacy Blue Iris MQTT alert topics are disabled in the Node-RED `Blue Iris` tab. Blue Iris should no longer be treated as the object-detection or phone-alert source.

**History (2026-08-26):** until this date those nodes were only *renamed* "legacy BI disabled" — none had the disabled flag set, so the `/frontyard`, `/backyard`, `/garage`, `/doorbell`, `/bigkitty` `http in` webhooks and the `kitchen_alert`, `garage_alert`, `backyard_alert`, `sideyard_alert`, `driveway_small_alert`, `driveway_alert/trigger` `mqtt in` nodes were all still live. While Deepstack filtered BI alerts this was invisible; once Deepstack was turned off in Blue Iris (2026-08-25), BI's raw-motion "Web request" alert actions started hitting the webhooks. The man-door spotlight then ran a self-sustaining loop every evening: BI backyard alert → `/backyard` → Hubitat spotlight on → 5-min off timer → the light switching off registers as motion on the backyard cam → new alert → on again (started at the `sunset` gate, ~20:29, on 08-25 and 08-26). All 11 nodes were genuinely disabled (`d: true`) via `PUT /flow/9ae0a3d4d3f8a27a` on 2026-08-26; the webhooks now return 404. The equivalent lighting/alert behavior is already handled by the `Frigate alert/light filter` function below (output 3 = backyard person → spotlight chain).

Blue Iris cameras (driveway, driveway2, frontdoor, garagedoors, garagehousedoors, backyard) still have "Web request" alert actions configured on the BI side; they now just get a 404 and can be removed at leisure.

Current Jetson alert behavior:

```text
Mode gate: input_select.mode is Night or Away
Pushover debounce: one alert per camera every 5 minutes
Alert cameras: driveway_small, side_yard, garage_2, backyard, garage, front_door, kitchen_cam
Object labels: all labels, except car is ignored on garage and garage_2
Snapshot source: http://192.168.10.197:5000
```

Light automation behavior remains narrower:

```text
Outside/porch/garage motion helpers are triggered from person detections only.
side_yard and backyard must be inside the property zone before alerts or light triggers are forwarded.
```

**Garage phantom light (2026-09-23 → 09-26):** two static objects were being confirmed as `person` under IR and cycling the garage light every 5–10 min all evening: the disc golf bag hanging on the right-edge rack (`garage`, box x≈0.95 y≈0.57, 70–77%) and the 3D printer on the floor in front of the house door (`garage_2`, box x 0.60–0.66 y 0.30–0.44, 70–72%, worse while printing). Frigate only publishes `type: new` once the *median* of the last 10 frame scores clears the threshold — a static object returns the same score every frame, so it passes that check trivially, which is why raising `garage` to `threshold: 0.75` / `min_initialized: 3` on 09-23 only halved the rate. These confirmed-but-brief objects usually never get a snapshot, so they do not appear in Frigate's event history; watch `frigate_jetson/events` on MQTT instead. Fix 09-26: `objects.mask` on both cameras (rack corner `0.90,0.48,1.0,0.48,1.0,0.76,0.90,0.76`; printer footprint `0.58,0.36,0.68,0.36,0.68,0.46,0.58,0.46` — that one sits in the house doorway, acceptable because the door contact lights the garage on its own). Backups `config.yml.bak-garage-fp-20260923-223658` and `config.yml.bak-garage-masks-20260926-221654`. Cheaper still: move the bag, turn off `switch.3d_printer_led` when idle.

## Detection Model

Detector:

```yaml
detectors:
  onnx:
    type: onnx
```

Model:

```yaml
model:
  model_type: yolo-generic
  width: 320
  height: 320
  input_tensor: nchw
  input_dtype: float
  path: /config/model_cache/yolov9-s-320.onnx
  labelmap_path: /labelmap/coco-80.txt
```

Frigate reports ONNX/CUDA-backed inference. Typical observed detector latency has been roughly `25-35 ms` with the expanded camera set.

## Hardware Acceleration

Global config:

```yaml
ffmpeg:
  hwaccel_args: preset-jetson-h264
```

Several NVR low-res detect streams override this with:

```yaml
ffmpeg:
  hwaccel_args: []
```

This is intentional. During testing, too many Jetson hardware decode sessions caused FFmpeg/NVDEC instability with errors like `NVVIDEO Video Dec Unsupported Stream`. CPU decoding the low-res detect streams kept the system stable while preserving GPU-backed object detection.

## Retention

The Jetson is not sized as the main video archive. Retention is intentionally tight:

```yaml
record:
  continuous:
    days: 0
  motion:
    days: 1
  alerts:
    retain:
      days: 1
      mode: motion
  detections:
    retain:
      days: 1
      mode: motion

snapshots:
  enabled: true
  retain:
    default: 1
```

If retention is increased, add/mount dedicated media storage first. Do not assume the Jetson root disk is enough for long-term camera recording.

## Camera Map

NVR at `192.168.40.90`:

```text
channel 1 -> driveway_small
channel 2 -> side_yard
channel 3 -> nvr_ch3, not yet named
channel 4 -> garage_2
channel 5 -> backyard
channel 6 -> garage
channel 7 -> nvr_ch7, disabled
channel 8 -> front_door
channels 9-16 -> tested unavailable/forbidden
```

Other cameras:

```text
simon_cam
claire_cam_master
kitchen_cam
doorbell
```

Current enabled cameras:

```text
driveway_small
side_yard
nvr_ch3
garage_2
backyard
garage
front_door
simon_cam
claire_cam_master
kitchen_cam
doorbell
```

Disabled:

```text
nvr_ch7
```

## Doorbell Special Case

The doorbell matters for LLM visitor descriptions, so it uses the main/high-res stream for detection snapshots:

```yaml
doorbell:
  detect:
    fps: 3
  ffmpeg:
    inputs:
      - path: rtsp://127.0.0.1:8554/doorbell_record
        input_args: preset-rtsp-restream
        roles:
          - audio
          - detect
          - record
```

The 3 FPS cap is intentional. High-res doorbell detect at the default FPS caused skipped frames. At 3 FPS it stabilized while preserving high-resolution alert images.

Note: global audio is disabled:

```yaml
audio:
  enabled: false
```

The doorbell input still lists the `audio` role because it was inherited from the prior config. If audio events are needed later, enable/configure audio explicitly and retest load.

### Doorbell LLM snapshot path

The Doorbell tab (`44288ef567552e5a`) fetches the Frigate event snapshot
(`/api/events/<id>/snapshot.jpg` on `:5000`), and `Validate snapshot image`
(`doorbell_snapshot_image_guard_v1`) checks it is really a JPEG/PNG. A failure
retries once after 1 s; a second failure goes to `Frigate Live Frame Fallback`
(`/api/doorbell/latest.jpg`, full 2560x1920 since the doorbell detects on its
record stream); if that fails too, output 4 "Snapshot Unavailable" logs it and
suppresses TTS/LLM. The last step was a Blue Iris fallback until 2026-10-06 — it
had been disabled since the BI webhook cleanup, so a double Frigate failure used
to vanish silently. Over 2026-08-13..10-06 Frigate failed once and the retry
succeeded. Pre-change tab copy:
`/home/pi/nodered/data/projects/nodered_n100_mini/doorbell-tab-before-frigate-fallback-20261006.json`.

### Doorbell LLM (2026-11-29)

Visitor descriptions come from Claude (Fable 5.2 low) via the beelink
`claude-knowledge` service `POST 127.0.0.1:8816/vision`
(`voice-assistant/knowledge-service/README.md`), racing the GX10 local VLM
(`192.168.10.187:8095`, qwen3-next) which wins only after 3 s; generic "Someone is
at the door!" after 6.5 s. Before 2026-11-29 the primary was OpenRouter
`google/gemini-3-flash-preview`. Step labels in MariaDB `flow_steps`:
`Claude Response` / `Claude Error` (older runs: `OpenRouter ...`). Note
`flow_runs` epoch times are UTC.

### Talking doorbell (rebuilt 2026-12-16)

Code `/home/pi/doorbell_tts` (container `doorbell-tts-shim`, :8092); trigger = Node-RED tab
"Doorbell Converse Trigger". Replies come from Claude through `claude-knowledge`
`POST :8816/doorbell` (Opus 5.5 low -> Haiku 5.5 low, two warm spares), with local Qwen as fallback.

- The doorbell is FULL duplex (firmware TalkAbility = FDX; mic measured live while speaking). Its
  own voice leaks into the mic for only the first ~1 s of a clip. Mic lag over RTSP is ~0.3 s. The
  old "2.5 s inherent RTSP latency" was ffmpeg probing plus reopening the stream every turn;
  HTTP-FLV opens slower than RTSP.
- The doorbell silently drops a clip sent 0.2 s after the previous one ended; `CLIP_GAP_S` (1.0) prevents it.
- Echo: a faint trace of its own voice (~25 RMS) survives the doorbell's canceller and transcribes as
  words. Until 1 s after our last word, speech must also be visitor-loud (`ECHO_RMS` in `mic.py`).
- Interruptions: loud clear speech over a line cuts it off (go2rtc POST with empty `src`), then 2 s
  before the next clip (`CUT_GAP_S`). Whether clips play sooner after a cut is unproven: the doorbell's
  own mic can't confirm playback, a person has to listen. One always-open speaker channel (go2rtc
  pulling an endless mu-law WAV over HTTP) connects, but nobody has confirmed it is audible.
- Turn-taking: Claude answers `<wait>` to a sentence that breaks off, and we then listen up to 3 s
  (`UNFINISHED_WAIT_S`) for the rest. Talking over a reply within 2 s of its start (`REJOIN_S`)
  withdraws it and joins both halves of what the visitor said.
- One mic stream stays open per visit. Silero VAD (`shim/mic.py`) replaced webrtcvad, which scored
  porch noise as speech. 450 ms of quiet ends a turn; talking again cancels the pending answer.
- The system prompt must stay static (warm spares hold it); per-visit facts go in `_visit_prompt`.
- Each turn logs `response N.NNs` = visitor's last word to our first: `docker logs doorbell-tts-shim`.
- Offline replay of a recording, no sound: run the image with `MIC_FILE=... DRY_SPEAK=1 CONVO_ALERT=0`.
- Alert and live page (2026-12-20): no end-of-visit summary any more. The first real visitor words
  send one Pushover alert (device from `GET :1880/pushover/device/brad`) linking to
  `:8092/v/<token>`: transcript, camera still (Frigate latest.jpg), Lookout links, quick replies and a
  text box that speak through the doorbell. Claude's `<notify>` tag (signature, asking for someone,
  urgent) sends one priority-1 alert. Once the household speaks the doorman stays quiet until "Let it
  answer", and the visit stays open while they keep talking (`OWNER_HOLD_S` 60). They can still talk
  for 10 min after it ends. Records: `/home/pi/doorbell_tts/data/visits/<token>.json`, 14 days.
  The token in the URL is the only protection (LAN/WireGuard only).
- Test mode: `http://192.168.10.217:1880/doorbell-test` (10 min, then off by itself) skips the
  front-door hold, the 3 min cooldown and the VLM wait. Step off the doormat and back on to retrigger.
  Live video on that page: WebRTC of Lookout's `doorbell_hd` (reads the main-stream connection
  Lookout's recorder already holds, so no extra camera connection), signalled via the shim with
  the Lookout token in `cecret_lake/doorbell_tts/lookout_token` (role `doorbell`: doorbell only,
  no history; added to `cecret_lake/lookout/auth.json` on both the beelink and the Optiplex,
  backups `auth.json.bak-20261220`).
  The page also shows the live state: doormat zone, why a trigger was blocked, phase, speech meter and
  a turn log (from `/doorbell-test/status` in Node-RED and `:8092/debug` in the shim).
- Rollback: image `doorbell-tts-shim:rollback-20261216` + `.env.bak-20261216`.

### Doorbell alert mute ("Disable doorbell alerts?")

The phone-notification "Disable" action turns on `input_boolean.disable_doorbell_alerts` (auto-off after 4 hours, Blue Iris tab). Turning it on also sets BI profile 3 / global `cameraProfile=3`, but `cameraProfile` is NOT a reliable mute: the Day/Evening mode change, Away Presence, Bedtime Routine, the front-door 5-min revert and the 60-s BI profile poll all rewrite it. On 2026-10-01 the 19:00 Day→Evening change reset it to 1 mid-mute and three visitor alerts leaked. Since then the Doorbell tab (`44288ef567552e5a`) checks the boolean itself (`doorbell_alert_disable_flag_state_v1` → `doorbell_alert_disable_flag_switch_v1`, passes unless state is `on`, so HA-unavailable fails open) before the `cameraProfile` "1 and 2" switch. The package-at-door branch is not gated by it.

**Roasting Mode (2026-12-15).** Node-RED tab `Roasting Mode` (`14baa4eabd6603e0`) turns on
`disable_doorbell_alerts` (which also pauses the front-door 5-min auto-lock, Locks tab) and
`disable_doorbell_chatty` from coffee-roaster preheat (`sensor.bullet_r2_state`) until 10 min
after the drop; a back-to-back preheat/roast keeps it going, 4 h cap. It only releases switches
it turned on itself. State: flow context `roasting_mode`. To stop it, disable the tab.

**`cameraProfile` no longer involves Blue Iris (2026-10-06).** It is Node-RED's own
flag: 1/2 = normal, 3 = doorbell and package alerts quiet. Writers: the Blue Iris tab
(mode change → 1/2, front door opened → 3 with the 5-min revert, the disable-doorbell
boolean → 3/1) and `GET /bi-profile-change?profile=N` (used by Away Presence, Bedtime
Routine and the Blue Iris tab's "Profile N via central BI" nodes). That endpoint now
sets the flag directly and answers at once; it used to ask Blue Iris to switch and copy
Blue Iris's answer back, and a 60-s poll let Blue Iris overwrite the flag. The poll,
`Call BI admin`, `Poll BI admin` and `Build BI status request` are disabled. Readers that
matter are the two "1 and 2" switches on the Doorbell tab (visitor alert, also gated on
the boolean; Package at Door, gated only on the flag); the seven on the Blue Iris tab
have no live input. Pre-change tab copy:
`/home/pi/nodered/data/projects/nodered_n100_mini/blueiris-tab-before-profile-decouple-20261006.json`.

## Known Limits

1. NVR session limits

Adding channels 1-7 with both detect and record created too many RTSP sessions against the NVR. The NVR returned `503 Service Unavailable`.

Current mitigation:

```text
extra NVR cameras are detect-only
front_door remains detect+record
nvr_ch7 remains disabled
```

2. Jetson hardware decode limits

Too many hardware-decoded NVR streams caused FFmpeg/NVDEC errors. Low-res NVR detect streams use CPU decode via `hwaccel_args: []`.

3. Storage

Storage growth is the main risk if Frigate is used like a recorder. Keep retention tight or add dedicated storage.

4. Stream source reliability

Historical short outages were seen for `kitchen_cam` and `doorbell`. Similar issues also appeared on the legacy host, so these are likely camera/network/source issues rather than Jetson overload.

## Health Checks

Container health:

```bash
cd /home/pi/frigate
docker compose ps
docker inspect -f 'restart_count={{.RestartCount}} status={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{end}}' frigate
```

Resource usage:

```bash
docker stats --no-stream frigate
free -h
df -h / /home/pi/frigate
du -sh /home/pi/frigate/media
```

Camera/detector stats:

```bash
docker exec frigate sh -lc 'python3 -c "import json, urllib.request; s=json.load(urllib.request.urlopen(\"http://127.0.0.1:5000/api/stats\")); print(\"camera_fps=%s process_fps=%s skipped_fps=%s detection_fps=%s inference_ms=%s gpu=%s\" % (s.get(\"camera_fps\"),s.get(\"process_fps\"),s.get(\"skipped_fps\"),s.get(\"detection_fps\"),s[\"detectors\"][\"onnx\"][\"inference_speed\"],s.get(\"gpu_usages\",{}).get(\"jetson-gpu\",{}).get(\"gpu\"))); [print(\"%s camera=%s process=%s skipped=%s detect=%s\" % (n,c.get(\"camera_fps\"),c.get(\"process_fps\"),c.get(\"skipped_fps\"),c.get(\"detection_fps\"))) for n,c in s[\"cameras\"].items()]"'
```

Recent stream/MQTT errors:

```bash
docker logs --since 30m frigate 2>&1 | grep -Ei 'mqtt|Ffmpeg process crashed|Unable to read frames|No frames received|Service Unavailable|wrong response|Server returned 404|Unsupported Stream|timeout'
```

Expected healthy signs:

```text
container: running healthy
restart_count: 0, unless intentionally restarted
skipped_fps: near 0 after startup settles
inference_speed: usually about 25-35 ms
host swap: low/stable
MQTT: no repeated disconnect loop
```

## Validation Baseline

After the expanded camera set and MQTT work, a healthy sample looked like:

```text
camera_fps=41.8
process_fps=41.9
skipped_fps=0.0
detection_fps=15.1
inference_ms=28.48
gpu=99.8%
Docker CPU around 2.0-2.3 cores
Frigate RAM around 2.5-2.8 GiB
```

Single samples vary with motion. Judge health by sustained skipped FPS, restarts, logs, detector latency, and memory/swap trends.

## Editing Workflow

Before edits:

```bash
cd /home/pi/frigate
cp config/config.yml config/config.yml.bak-$(date +%Y%m%d-%H%M%S)
```

Validate YAML:

```bash
docker compose config --quiet
docker exec frigate sh -lc 'python3 -c "from ruamel.yaml import YAML; YAML().load(open(\"/config/config.yml\")); print(\"yaml ok\")"'
```

Apply:

```bash
docker compose restart frigate
```

Wait for health:

```bash
docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' frigate
```

Then check stats/logs using the commands above. Expect startup churn for about 1 minute after restart.

## Secrets

Camera credentials are stored through `/home/pi/frigate/.env` and referenced as:

```text
{FRIGATE_CAMERA_PASSWORD}
```

Do not paste real RTSP passwords into this guide or into shared logs. When sharing logs, redact RTSP URLs.

## Future Work

Recommended next steps:

```text
move Home Assistant automations to frigate_jetson topics
rename nvr_ch3 once identified
decide whether nvr_ch7 should stay disabled or replace another NVR channel
keep Blue Iris as stream/recording authority
add dedicated Frigate media storage before increasing retention
```
