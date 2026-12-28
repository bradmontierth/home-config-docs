# Kitchen Dashboard Display Guide

This guide documents the custom kitchen touchscreen dashboard in
`/home/pi/dashboard_webapp`, shown by the kiosk browser on `display-pi`.

## Hosts And URLs

Main app host:

```text
beelink / 192.168.10.217
repo: /home/pi/dashboard_webapp
dashboard: http://192.168.10.217:8777/
slideshow source: http://192.168.10.217:9021
```

Display host:

```text
ssh display-pi
hostname: kitchen-display-pi
LAN IP: 192.168.10.92
```

The kitchen display browser is plain Chromium in kiosk mode. It is not
Playwright. Playwright may be useful for screenshots against `:8777`, but it is
not part of the live display.

## Architecture

The main dashboard runs in Docker on the Beelink:

```text
dashboard_webapp container
  FastAPI backend
  static frontend under app/static
  Home Assistant websocket/REST integration
  narrow HA service proxy for allowlisted actions
```

### Cameras (in the page since 2026-12-28; VLC and its helper are retired)

One full-screen camera view, `#camera-view` in `app.js` (`cam*` functions), with its state in
`app/cameras.py`. Touch, voice and the doorbell all use the same calls:

```text
POST /api/camera/open/{simon|claire|doorbell}   503 if the kiosk does not confirm within 3 s
POST /api/camera/close[?stream=doorbell]        with stream: only if that camera is showing
POST /api/camera/audio/play/{stream}, /api/camera/audio/mute
GET  /api/camera/status                         {"running", "stream", "session"}
```

- **Video**: WebRTC from Lookout's go2rtc on the Optiplex. `<cam>_tile` (low-res, always running)
  shows first, `<cam>_kitchen_display` (1440-wide H.264, converted on demand) takes over 0.4 s after
  its first frame. Signalling goes dashboard -> Lookout `/api/webrtc` with the `kitchen` token
  (`/home/pi/cecret_lake/dashboard_webapp/lookout_token`; role in lookout/auth.json: these three
  cameras, no history, no PIN). Media goes Optiplex:8555 -> kiosk directly.
- **Only the kiosk can watch** (by IP, `CAMERA_VIEWER_IPS`). Any other browser's camera tile still
  opens the view on the kitchen screen, not on itself.
- **TCP only**: `tcp_only()` strips UDP candidates. Over UDP, lost packets sometimes left Claire blank.
- **Never a stale picture**: "Not live" after 3 s without frames, reconnect after 6 s, and reconnect
  when more than 1 s behind live (a 4 s dropout left TCP video 1.5 s late until this was added).
- **Audio** is on the kitchen speakers through HA. Closing stops it only if a camera's audio is on, so
  music survives. The doorbell flow plays its own audio, so it opens with `?audio_started=true`;
  without that, Back would leave the porch sound running.
- **Z-order**: 1050, over the dashboard and app overlay, under timers, voice cards and captions.
- **Voice**: orchestrator `camera.py` -> `CAMERA_HELPER_URL` (now `http://192.168.10.217:8777/api/camera`),
  audio 2.5 s after opening so the spoken reply finishes first.
- **Doorbell**: Node-RED `Doorbell` tab opens on a confirmed Frigate person and closes after 60 s.

Measured on the kiosk 2026-12-28 (filmed at 240 fps): 0 skipped frames for both VLC and the page, equal
frame pacing, ~25% total CPU. First picture 0.6-0.8 s, sharp 1.2-2.1 s, against 3.7-4.0 s for VLC.
Hardware decoding was not smoother and started 0.6-1 s slower, so `--disable-accelerated-video-decode`
stays. Test kit: `diagnostics/camera-trial/` (local only, not in git).

Rollback (needs all of it): image `dashboard_webapp:before-cameras`, image
`voice-orchestrator:before-cameras-20261228`, the Doorbell tab backup
`/home/pi/nodered/nr_doorbell_tab_before_cameras_*.json`, `.env` lines from
`home_config/.local/dashboard.env.before-cameras`, and on display-pi
`systemctl --user enable --now kitchen-vlc-helper.service` (files are still there).

## Deploy / Update

Important: code is baked into the Docker image via `COPY app ./app`. Editing
source files and reloading Chromium is not enough.

After changing dashboard code:

```bash
cd /home/pi/dashboard_webapp
docker compose up -d --build
```

For a hard rebuild:

```bash
cd /home/pi/dashboard_webapp
docker compose build --no-cache
docker compose up -d
```

Reload the kiosk browser after deploy:

```bash
ssh display-pi 'pkill chromium || true'
ssh display-pi 'DISPLAY=:0 XDG_RUNTIME_DIR=/run/user/1000 chromium --kiosk --password-store=basic --disable-accelerated-video-decode --noerrdialogs --disable-infobars --check-for-update-interval=31536000 --no-first-run "http://192.168.10.217:8777/?v=$(date +%s)" >/tmp/kitchen-dashboard-chromium.log 2>&1 &'
```

Slideshow video AUDIO plays on the kitchen voice satellite (kitchen-speaker
:8781), not the display — the display has no speaker and the video element
stays muted by design. The slideshow service extracts WAVs at transcode time
and relays them via the satellite's `/media/play`/`/media/stop` (music ducks
automatically; wake words and alarms kill the clip audio). Expect a small
A/V offset (two devices, no shared clock) — acceptable per Brad until the
display-pi power supply is fixed; a local USB speaker would give perfect
sync (then unmute in viewer.html and add
`--autoplay-policy=no-user-gesture-required` to the launch line: the tap
lands on the dashboard overlay, not inside the iframe, so the iframe has no
user activation of its own and unmuted play() is otherwise rejected).

Slideshow full screen (2026-12-14): a tap or voice ("play the video", "play
the picture", "make the picture big"; "make the picture small" shrinks it) makes
it full screen. It returns to the corner after 10 min idle, and that timer is
held while a video plays. Ending a video no longer shrinks the tile. The voice
command is `slideshow_play` (orchestrator `slideshow.py`, kitchen/family-room
mics only, silent turn). The viewer page is served `no-cache` and the iframe src
gets a per-load `?v=` because the kiosk once kept a stale cached viewer across
a relaunch.

Slideshow videos on/off (2026-12-18): toggle at `http://192.168.10.217:9021/settings`
(deliberately not on the kitchen screen; currently off). Saved in the slideshow
DB, it overrides the `SHOW_VIDEOS` env default. API: `GET/POST /api/settings`
with `{"videos": true|false}`. The viewer polls every 15 s: off stops a playing
clip and purges queued ones, on refills the queue. No restart needed.

For live debugging, add `--remote-debugging-port=9222` (localhost-only on
display-pi; tunnel with `ssh -f -N -L 9223:127.0.0.1:9222 display-pi`). A CDP
driver that can evaluate JS and dispatch real touch taps/swipes lives in the
session scratchpad pattern: connect with websocket-client using
`suppress_origin=True` (chromium 403s unknown WS origins otherwise).

**Screenshotting a page without touching the live display** (learned 2026-07-27):
`chromium --screenshot` captures *before first paint* on display-pi (you get a blank
white PNG, exit 0) and `--virtual-time-budget` hangs indefinitely. Drive CDP instead —
`diagnostics/touchscreen/headless-shot.py` launches its own headless Chromium on port
9223, navigates, waits, and captures:

```bash
scp home_config/diagnostics/touchscreen/headless-shot.py display-pi:/tmp/
ssh display-pi 'python3 /tmp/headless-shot.py "http://192.168.10.217:8777/" /tmp/x.png --wait 8'
ssh display-pi 'python3 /tmp/headless-shot.py "http://…" /tmp/x.png --click "#apps .app-card:last-child"'
```

It renders at real kiosk resolution while the visible session keeps running, which is
what you want for reviewing a layout. `cdp.py` in the same folder is the other tool:
it attaches to the *live* kiosk on 9222 to evaluate JS. For the live screen itself,
`grim` still works. Note `websockets` needs `origin=None` or Chromium 403s the socket.

`--password-store=basic` is REQUIRED (learned 2026-07-09): without it Chromium
may pop a GNOME "choose password for new keyring" dialog and hang before
loading anything — symptom is zero HTTP traffic from the kiosk and an empty
chromium log. Debug a mystery blank/stuck display with a screenshot:
`ssh display-pi 'WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/1000 grim /tmp/shot.png'`.

`--disable-accelerated-video-decode` is REQUIRED (learned 2026-07-10): with
hardware decode, slideshow videos starve the Pi's GPU memory (chromium log
fills with `Unable to initialize SkSurface` / `MakeFromBackendTexture()
failed`) and parts of the page silently stop repainting — the header clock
freezes while video/radar keep moving. Software decode of the pre-transcoded
720p clips is fine and page paint stays healthy. (May also be aggravated by
the display-pi low-voltage condition — power supply still needs attention.)

### White slideshow recovery (2026-09-21)

The slideshow frame went white and stopped answering tap messages while the
rest of the dashboard remained live. Immich slideshow HTTP/feed/image serving
was healthy, but the kiosk stopped requesting photos at 14:29. The Pi kernel
logged `vc4-drm gpu: swiotlb buffer is full` at 14:13. Its Chromium process
had been running for 17 days without `--disable-accelerated-video-decode`:
the flag was documented above but missing from the persistent launcher.
GPU resource exhaustion is the suspected trigger; no renderer crash report
was available to establish the exact cause.

Added the flag to `/usr/local/bin/kitchen-display-chromium` on display-pi and
synced the launcher reference in `display-pi-monitoring/kitchen-display-chromium`.
The previous launcher is backed up beside it as `.bak-20260921`. Relaunching
Chromium restored photos; injected touchscreen taps verified fullscreen and
return to the dashboard. Keep this flag in the persistent launcher when
updating kiosk startup, not only in one-off launch commands.

Recurred 2026-12-08 07:17 (Chromium up 12 days, undervoltage logged at the same
minute). Fix: relaunch Chromium. A nightly 03:30 kiosk restart timer now prevents
long uptimes and keeps taps snappy; see `display-pi-monitoring-guide.md`
("Nightly kiosk restart"). On-demand: `ssh display-pi 'systemctl --user start kitchen-display-restart.service'`.

The app route `/` also cache-busts `app.js`, `styles.css`, and `editorial.css`
using their mtimes. Still relaunch/reload Chromium after a deploy.

## Current Dashboard Features

Layout is primarily controlled by `app/static/editorial.css`, not just
`styles.css`.

Current high-level layout:

- Top/weather band includes Indoor Climate, Outside, Radar, and Family
  slideshow.
- Hourly forecast is its own row beneath the climate/weather area.
- Family slideshow no longer overlaps radar.
- Energy panel spans the right column with larger Powerwall / solar / usage /
  vehicle readouts.
- Cameras are portrait buttons; Doorbell uses `doorbell.png`.
- Voice `ask` answers (2026-11-20) have two views in `#assistant-popup.ask-mode`:
  glance (spoken headline auto-fit 88→52px, faded peek + "Full answer" tab) and
  read (`.ask-read`: tap anywhere; headline becomes a header bar, tap it to go
  back; full answer fills the screen with ▲/▼ page buttons). Full answers render
  light markdown via `renderAnswerText()` (DOM only, no innerHTML), shared with
  the past-answers browser. Logic: `askSetView` / `askFitHeadline` in `app.js`.

Energy / vehicle details:

- Solar live: `sensor.tesla_powerwall_3_pw3_total_solar`
- Power out live: `sensor.tesla_powerwall_3_pw3_total_power_out`
- Grid outage: `binary_sensor.powerwall_grid_outage`
- Solar today: `sensor.solar_powerwall_energy_daily`
- Usage today: `sensor.daily_home_and_heat_pump_energy`
- Usage/solar today are quiet sub-details, not Lovelace-style cards.
- The Powerwall popup treats `sensor.tesla_powerwall_3_pw3_total_power_out`
  as signed flow: positive means discharging/out; negative means charging/in.
  Negative flow is shown as a charging state instead of a reserve forecast.
- The Energy panel always shows grid telemetry state. During an outage it
  displays a prominent amber **GRID OUT · POWERWALL BACKUP** pill and adds a
  subtle amber border/tint to the full panel. Healthy grid service shows a
  quiet green **Grid connected** pill. Missing/stale telemetry shows
  **Grid status unavailable** rather than implying that the grid is healthy.
- Vehicle charge rate is shown in amps because HA exposes current cleanly; kW
  would need an estimate from amps and voltage.

Tesla entities:

```text
Model Y battery:       sensor.modely_modely_battery_level
Model Y plugged:       sensor.modely_modely_plugged_in
Model Y amps:          sensor.modely_actual_charger_current
Model Y time-to-full:  sensor.modely_time_to_full_charge
Model Y distance:      sensor.modely_modely_distance_away
Model Y geofence:      sensor.modely_modely_geofence

Model 3 battery:       sensor.model3_model3_battery_level
Model 3 plugged:       sensor.model3_model3_plugged_in
Model 3 amps:          sensor.model3_actual_charger_current
Model 3 time-to-full:  sensor.model3_time_to_full_charge
Model 3 distance:      sensor.model3_model3_distance_away
Model 3 geofence:      sensor.model3_model3_geofence
```

Tesla charge popup uses global HA booleans:

```text
input_boolean.tesla_charge_asap
input_boolean.tesla_charge_tonight
```

These are global charging-mode selectors, not per-car commands.

## Camera And Audio Streams

The `*_kitchen_display` streams are in Lookout's `go2rtc/go2rtc.yaml` on the Optiplex (Quick Sync,
1440 wide, the camera's real 15 fps, only while viewed). The Pi 4 cannot decode the cameras' native
2560x1920 / 4K streams.

go2rtc trap (fixed 2026-12-28): its built-in `h264/vaapi` template contains `-g 50` and comes after our
`#raw` options, so every `-g N` there was ignored and keyframes came 3.3 s apart. That, plus ffmpeg's
default stream probing (~2 s), was most of the old "VLC takes 5 seconds" wait. The config now overrides
the template and uses `#input=fast` for these streams.

Audio uses the Jetson restreams (`AUDIO` in `app/cameras.py`). Music Assistant logs a harmless
`Error while parsing radio URL` for them.

History: Blue Iris HTTP endpoints were dropped 2026-07 because any network stall became permanent lag.

Audio target:

```text
media_player.squeezeplay_e4_5f_01_67_1e_56
```

Do not add legacy DLNA/gmediarender targets back into the code. The old DLNA
paths are being deprecated and should not clutter the helper or allowlists.

## Panel And Compositor

### Panel orientation: 180-degree rotation REMOVED (2026-08-12)

The display used to run rotated 180 degrees in software because the original
3D-printed case had misaligned VESA holes and had to be hung upside down. A
corrected case was printed and the panel is now mounted right side up, so both
software counter-rotations were removed:

- `/boot/firmware/cmdline.txt`: `video=HDMI-A-1:1920x1080@60,rotate=180` is now
  `video=HDMI-A-1:1920x1080@60`. Takes effect on reboot.
  Backup: `/boot/firmware/cmdline.txt.bak-20260812`.
- `/etc/udev/rules.d/99-touchscreen-rotation.rules` (which set
  `LIBINPUT_CALIBRATION_MATRIX="-1 0 1 0 -1 1"` on the ILITEK panel) is
  deleted; libinput now uses the identity matrix.
  Backup: `display-pi:/home/pi/99-touchscreen-rotation.rules.bak-20260812`.

Both layers must move together — reverting only one gives you a picture and a
touch surface that disagree. To go back to an upside-down mount, restore both
backups and reboot.

Verify both layers after any orientation change (a `grim` screenshot can NOT
confirm this — screencopy composites in logical space, so it always looks
upright no matter how the panel is hung):

```bash
# picture: no rotate= in the live cmdline, and one plane at rotation=1 (none)
ssh display-pi 'grep -o "video=[^ ]*" /proc/cmdline; sudo bash /tmp/plane-mon.sh'

# touch: identity matrix, and an injected tap reports where you aimed
ssh display-pi 'sudo libinput list-devices | grep -A16 "ILITEK ILITEK-TP" | grep Calibration'
ssh display-pi 'sudo nohup timeout 30 libinput debug-events \
  --device /dev/input/by-id/usb-ILITEK_ILITEK-TP-event-if00 >/tmp/li.log 2>&1 &'
ssh display-pi 'sudo bash /tmp/touch-tap.sh 7680 356'   # raw -> top-center
ssh display-pi 'grep TOUCH_DOWN /tmp/li.log'            # expect ~46.9/3.7 (%)
```

Right side up, raw (7680, 356) reports `46.87/ 3.71`; upside down the same tap
reported `53.13/96.29`. That percentage pair is the fastest unambiguous check.

`WLR_SCENE_DISABLE_DIRECT_SCANOUT=1` in `/etc/environment` is deliberately
left in place (see the flip bug below); with rotation gone its precondition no
longer exists, but the variable is harmless and removing it would re-arm a
subtle bug for no gain.

### The flip bug: root cause and fix (2026-07-04, now moot)

This bug required the 180-degree rotation removed above, so it can no longer
occur. Kept because the mechanism explains why the env var is set.

The overlay flipping to the bottom-right upside down was never a Tk redraw
problem. Root cause: Raspberry Pi OS ships a patched wlroots
(`0.19.1-1+rpt*`, patch `0009-scene-Allow-scanout-of-a-single-overlay`) that
opportunistically places a small surface like the 640x86 overlay window on a
vc4 hardware overlay plane. The display's 180-degree rotation comes from the
kernel cmdline (`video=HDMI-A-1:1920x1080@60,rotate=180`), which wlroots
applies as plane `rotation=4` (rotate-180) on the primary plane only — the
overlay plane got `rotation=1` (none), so its content appeared unrotated:
bottom-right, upside down, on the physically flipped panel. Plane offload
toggled per-commit with damage, which is why each tap swapped the position
back and forth and why the bug was intermittent. grim screenshots never
showed the problem because screencopy composites in software.

Fix: `WLR_SCENE_DISABLE_DIRECT_SCANOUT=1` in `/etc/environment` on
display-pi. Upstream wlroots gates the entire scanout path (including the
RPi overlay-plane patch) on this variable. Note `~/.config/labwc/environment`
does NOT work for this — vars set there did not propagate on this build; use
`/etc/environment`, which requires a session restart
(`sudo systemctl restart lightdm`) to take effect. Perf cost is nil for the
camera use case: with the overlay on screen the primary plane was already
composited.

Verify the fix state (exactly one plane; `rotation=1` / none since 2026-08-12,
`rotation=4` back when the panel was flipped):

```bash
ssh display-pi 'sudo bash /tmp/plane-mon.sh'   # from diagnostics/touchscreen/
```

Because the flip is fixed at the compositor level, the old rule "keep the
overlay visually static" no longer applies — button states, status text, and
the pulse acknowledgement popup are safe now.

Older history (pre-2026-07-04, kept for context):

- Back-only Tk overlay worked; visual mutations appeared to trigger the flip
  (in reality they just forced commits that re-rolled the plane-offload dice).
- Chromium overlay avoided the flip but was heavier, caused low-voltage
  pressure, could be buried behind VLC after tapping the video, and sometimes
  invoked the on-screen keyboard.

The helper still has an `/overlay` HTML route from the Chromium experiment, but
the active launch path is `back_overlay.py`. Treat the HTML overlay as legacy
unless it is intentionally revived.

## Touchscreen And Multi-Touch

The Waveshare 13.3" panel's ILITEK ILITEK-TP USB controller is a true
10-point multi-touch device (ABS_MT slots 0-9, raw coordinate space
16384x9600).

Its `/dev/input/eventN` number is NOT stable across reboots — it was `event0`
for a long time and came up as `event4` after the 2026-08-12 reboot, with
`event0` now the `vc4-hdmi-0` audio device. Always address the panel by its
stable symlink `/dev/input/by-id/usb-ILITEK_ILITEK-TP-event-if00` (that is now
the default in the `diagnostics/touchscreen/` scripts), or resolve the current
node with `sudo libinput list-devices | grep -A2 "ILITEK ILITEK-TP"`. Injecting
into the wrong node fails silently — the events go nowhere and nothing moves.

Fixed 2026-07-04: drag-to-scroll and pinch-to-zoom now work in the kiosk
Chromium. The dashboard previously behaved like a mouse pointer (tap = click,
no drag scrolling) because labwc was converting touch to pointer events via
`mouseEmulation="yes"` in `~/.config/labwc/rc.xml` on display-pi. Current
config (snapshot in `display-pi-monitoring/labwc-rc.xml`):

```xml
<touch deviceName="ILITEK ILITEK-TP" mapToOutput="HDMI-A-1" mouseEmulation="no"/>
```

How the layers divide responsibility:

- Touch coordinates need no rotation as of 2026-08-12: the panel is mounted
  right side up and `99-touchscreen-rotation.rules` is gone, so libinput uses
  the identity matrix. (Historically that rule applied
  `LIBINPUT_CALIBRATION_MATRIX="-1 0 1 0 -1 1"` at the libinput level, so it
  covered native touch and did not depend on mouse emulation.)
- labwc forwards native Wayland touch to Chromium (launched with
  `--ozone-platform=wayland`), which does its own gesture recognition
  (scroll, pinch, `navigator.maxTouchPoints` = 10).

Config changes in rc.xml apply live with `killall -SIGHUP labwc`; no session
restart needed.

Test without a physical finger using the scripts in
`home_config/diagnostics/touchscreen/` (scp to display-pi, run with sudo):

```bash
sudo bash touch-drag.sh        # one-finger vertical drag
sudo bash touch-pinch.sh       # two-finger pinch-out (zooms page)
sudo bash touch-tap.sh X Y     # tap at raw device coords
```

These inject events into the real `/dev/input/event0` via `evemu-event`
(package `evemu-tools`), exercising the full libinput -> labwc -> Chromium
path. To observe what the page receives, relaunch Chromium with
`--remote-debugging-port=9222 --user-data-dir=/tmp/chromium-cdp-test`
(Chromium 136+ refuses the debug port on the default profile) and use
`diagnostics/touchscreen/cdp.py '<js>'` on display-pi to evaluate JS.
Raw-to-screen coordinate mapping is direct since the rotation was removed
(2026-08-12): `screen_x = raw_x/16384 * 1920`, `screen_y = raw_y/9600 * 1080`.
While the panel was flipped it was inverted:
`screen_x = (1 - raw_x/16384) * 1920`, `screen_y = (1 - raw_y/9600) * 1080`.

Possible follow-up: with native touch, tapping a text input may summon
squeekboard more readily; `pkill squeekboard` if it sticks.

## Shade Calibration

Open the dashboard with:

```text
http://192.168.10.217:8777/?calibrate
```

Calibration behavior:

- Drag shade boxes to move them.
- Use corner handles to resize.
- Drag names independently.
- Save persists to `/api/covers/calibrate`.
- Overrides are stored in `data/cover_overrides.json`.
- The API refreshes the running app cover list in place; the next bootstrap/page
  load reflects saved positions without editing `config.py`.

Persistence depends on this Docker volume:

```yaml
./data:/app/data
```

The live `data/cover_overrides.json` may be root-owned because the container
runs as root. That is okay for the kiosk. A dev process running as `pi` may not
be able to overwrite it without fixing ownership.

## Verification Commands

Main dashboard:

```bash
curl -fsS http://127.0.0.1:8777/api/health
curl -fsS http://127.0.0.1:8777/api/bootstrap | python3 -m json.tool | head
docker logs --tail 100 dashboard_webapp
docker ps --filter name=dashboard_webapp --format '{{.Names}} {{.Status}}'
```

Open a camera on the kitchen screen:

```bash
curl -fsS -X POST http://192.168.10.217:8777/api/camera/open/simon
curl -fsS -X POST http://192.168.10.217:8777/api/camera/open/claire
curl -fsS -X POST http://192.168.10.217:8777/api/camera/open/doorbell
```

Check display processes:

```bash
ssh display-pi 'pgrep -a chromium || true; pgrep -a squeekboard || true'
```

If the on-screen keyboard appears and stays up:

```bash
ssh display-pi 'pkill squeekboard || true'
```

## Files To Know

Dashboard:

```text
/home/pi/dashboard_webapp/app/main.py
/home/pi/dashboard_webapp/app/config.py
/home/pi/dashboard_webapp/app/cameras.py
/home/pi/dashboard_webapp/app/static/index.html
/home/pi/dashboard_webapp/app/static/app.js
/home/pi/dashboard_webapp/app/static/styles.css
/home/pi/dashboard_webapp/app/static/editorial.css
/home/pi/dashboard_webapp/docker-compose.yml
/home/pi/dashboard_webapp/data/cover_overrides.json
```

Display Pi session/config:

```text
~/.config/labwc/rc.xml
~/.config/labwc/autostart
/usr/local/bin/kitchen-display-chromium
```

The display compositor is `labwc`. The touchscreen is rotated/mapped in labwc
config; be careful with overlay/window-manager changes.

## Assumptions

- Beelink remains `192.168.10.217`.
- Display Pi remains reachable as `display-pi` / `192.168.10.92`.
- Home Assistant is reachable from the dashboard container via
  `HA_BASE_URL=http://127.0.0.1:8123`.
- HA token is read from `/home/pi/cecret_lake/dashboard_webapp/ha_token`.
- Blue Iris remains `192.168.10.49:81`.
- The Immich slideshow remains external at `http://192.168.10.217:9021`
  (`:9010` is the separate legacy photo-app client).

## Avoid These Mistakes

- Do not assume a browser refresh picks up code changes; rebuild the Docker
  image.
- Do not add broad HA service proxies. Keep `/api/ha/service` allowlists narrow.
- Do not reintroduce legacy DLNA/gmediarender audio entities.
- Do not restart or kill the kiosk browser unless the user expects the visible
  display to change.

## Animal sound videos (2026-09-29)

The voice intent `animal_sound` now plays the selected lion, elephant and frog
clips as a dashboard overlay, with audio on the kitchen satellite. Exact
“what sound does a … make” phrases bypass classification. The assets are local
under `/home/pi/dashboard_webapp/data/animals`; no YouTube access is needed during
playback. See `/home/pi/dashboard_webapp/ANIMAL_VIDEOS.md` for sources, trim points,
import tooling, the kiosk ownership/session protocol, checks, and limitations.
The kitchen and family-room satellites end follow-up listening for successful
animal playback. Replay and Close are on screen; a new wake or timer interrupts.

## Music card (2026-12-26)

While music reaches the kitchen or the family-room TV, a card takes the radar's
grid slot (artwork, transport, 60px volume bar). It replaced the full-screen
now-playing pop-up; the large view opens only by tapping the artwork.

- Backend `app/music.py` holds one Music Assistant websocket, re-reads queues on
  events (and every 5 s) and pushes `{type:"music"}` over `/api/live`. Phone, voice,
  NFC and synced groups all show; bedroom-only music and announcements do not.
- Routes: `GET /api/music`, `POST /api/music/command`, `GET /api/music/art/{key}`
  (artwork is proxied because Tempo's stream URLs contain the Navidrome login).
- Commands go to the owner: a phone session via home-audio-adapter :8461, the
  kitchen speaker via nfc-jukebox :8769 (volume rules and the 1-hour hold), the rest
  straight to Music Assistant.
- The slider moves only the kitchen in a group, or the TV player when the TV plays
  alone. Dragging is relative; a tap or -/+ changes it by 5.
- Paused music stays 10 minutes. The kitchen reports a pause as `idle`; an idle queue
  that still has a current item is treated as paused.
- New speaker groups in home-audio-adapter `ROUTE_PRESETS` that include the kitchen or
  TV must also be added to `BRIDGE_QUEUES` in `app/music.py`.
- Scan pushes to `/api/jukebox/event` and the `show_music` voice event now only flip
  the slot from radar back to music.
- Tests: `.venv/bin/python -m unittest tests.test_music`.

The radar base map is Esri dark grey (dimmed in CSS); CARTO's tiles started
returning "API KEY REQUIRED" in December 2026.

## Speaker announcement captions (2026-10-03)

The text of anything said on the kitchen big speakers (MA player
`e4:5f:01:67:1e:56`) can be mirrored onto the kiosk as a transient line at the
top centre, under the masthead. Callers post:

```text
POST http://192.168.10.217:8777/api/announcement  {"text": "...", "source": "garage"}
GET  http://192.168.10.217:8777/api/announcements?limit=10   (last 20 kept in memory)
```

The backend broadcasts `{"type":"announcement",...}` over `/api/live`;
`announceShow()` in `app.js` renders it. A line stays for 10 s, plus 0.5 s per
word past ten words, capped at 25 s. Tapping a line dismisses it. Text over 70
characters drops from 40 px to 32 px. The same text within 30 s refreshes its
line instead of stacking, and at most three lines show. The stack sits at
z-index 12500, above every in-page overlay including the animal player and cameras. Voice
assistant replies are NOT sent here; they already have captions.

Node-RED feeds this from the five paths that can reach the kitchen speaker:

- the Kitchen Message subflow `587e7ece8eaefef2`;
- the Speaker Announcement subflow `cad921c2d0acb9ee`, only when the kitchen
  squeezelite is in its final player list;
- the Amp Speakers subflow `e711d48f74f78209`, likewise only when the kitchen
  is targeted;
- the Doorbell and Baby Monitor "Kitchen fast TTS" nodes.

These taps are live since 2026-10-03, deployed with one full deploy. Each is a
parallel branch ending in an `http request` node named "Dashboard: announcement
caption", with `requestTimeout` 3000, so the audio never waits on the
dashboard.

- **Kitchen Message:** `km_caption_fn01` branches off "Build TTS request + mode
  volume".
- **Speaker Announcement:** its "Message announcement" function gained a second
  output, which sends once and only when the kitchen squeezelite survives the
  player filters.
- **Amp Speakers:** "Prepare isolate + lease + TTS" uses its previously empty
  third output the same way.
- **Doorbell and Baby Monitor:** `db_caption_fn01` and `bm_caption_fn01`
  branch off each "Kitchen fast TTS".

The `source` field records which path fired. The catch nodes in Amp Speakers
are scoped to specific nodes, so a failed caption post cannot trip the
electrical amp fallback.

Verified 2026-10-03 with the Air Quality tab's manual inject (Kitchen Message
only). The caption POST and MA's "Playback announcement to player
Kitchen-Big-Speakers" landed within 7 ms of each other, and the line showed on
the real screen over an open jukebox popup.

Pre-deploy backup:
`/home/pi/nodered/nr_flows_backup_before_captions_20261003_112119.json`.
Subflow edits need a full Node-RED deploy (see `kitchen-speaker-guide.md`).

Preview without touching the live screen: run the freshly built image on a
spare port (`docker run --rm --network host --env-file .env -e
DASHBOARD_PORT=8810 ...`), then point `headless-shot.py` at it and post test
announcements to that port. Only one headless-shot can run at a time, because
both instances use CDP port 9223.


### Animal Library manager (2026-10-03)

Homepage now links to `http://192.168.10.217:8777/animals`. It imports YouTube
clips, edits aliases/timing, previews locally, and displays durable job progress
and retryable failures. Successful imports publish atomically; the orchestrator
reads the shared catalog from a read-only `/animal-library` mount, and the kiosk
refreshes automatically. Future animal additions require no container rebuild,
service restart, or browser reload. Full operational details and validation are
in `/home/pi/dashboard_webapp/ANIMAL_VIDEOS.md`.
