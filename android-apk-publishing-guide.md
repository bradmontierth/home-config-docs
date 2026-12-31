# Android APK Build And Publishing Guide

This guide documents the shared Android toolchain on this host, the safe Gradle
settings to use on a memory-constrained homelab server, and where locally built
APKs are published for the Home Services dashboard.

## Homepage APK Endpoints

The Home Services dashboard is configured in:

```text
/home/pi/homepage/config/services.yaml
```

APK links are under the `APK Downloads` section.

| App | Homepage link | Served file |
| --- | --- | --- |
| TTS Router | `http://192.168.10.217:3000/apk/tts-router-latest.apk` | `/home/pi/apks/tts-router-latest.apk` |
| Home Agent | `http://192.168.10.217:3000/apk/home-agent-latest.apk` | `/home/pi/apks/home-agent-latest.apk` |
| AntennaPod V2 | `http://192.168.10.217:3000/apk/antennapod-v2-latest.apk` | `/home/pi/apks/antennapod-v2-latest.apk` |
| Tempo | `http://192.168.10.217:3000/apk/tempo-latest.apk` | `/home/pi/apks/tempo-latest.apk` |
| Voice Notes | `http://192.168.10.217:3000/apk/voice-notes-latest.apk` | `/home/pi/apks/voice-notes-latest.apk` |
| STT Keyboard | `http://192.168.10.217:3000/apk/android-stt-latest.apk` | `/home/pi/apks/android-stt-latest.apk` |
| EV Planner | `http://192.168.10.217:3000/apk/ev-planner-latest.apk` | `/home/pi/apks/ev-planner-latest.apk` |
| Lookout | `http://192.168.10.217:3000/apk/lookout-latest.apk` | `/home/pi/apks/lookout-latest.apk` |
| SMS Gate (Messages fork) | `http://192.168.10.217:3000/apk/sms-gate-latest.apk` | `/home/pi/apks/sms-gate-latest.apk` |
| Dashboards (Grafana Mobile) | `http://192.168.10.217:3000/apk/grafana-mobile-latest.apk` | `/home/pi/apks/grafana-mobile-latest.apk` |
| Nanny Payroll | `http://192.168.10.217:3000/apk/nanny-payroll-latest.apk` | `/home/pi/apks/nanny-payroll-latest.apk` |
| Roaster | `http://192.168.10.217:3000/apk/roaster-latest.apk` | `/home/pi/apks/roaster-latest.apk` |
| Labels (MakeID printer) | `http://192.168.10.217:3000/apk/labels-latest.apk` | `/home/pi/apks/labels-latest.apk` |
| Windows Transcribe | `http://192.168.10.217:3000/apk/windows-transcribe-latest.exe` | `/home/pi/apks/windows-transcribe-latest.exe` |

Publish APKs with the F-Droid publish script (preferred — it also feeds the
phones' silent auto-updates; see `fdroid-repo-guide.md`):

```bash
/home/pi/fdroid/publish.sh <built-apk> <served-name-from-table-above>
```

It copies to `/home/pi/apks` (the direct links above) *and* to the self-hosted
F-Droid repo, verifies hashes and versionCode monotonicity, and regenerates
the signed index. The `.exe` is not an APK: publish it by plain copy to
`/home/pi/apks`. Homepage serves this directory from its `/apk/` path.

All app repos now derive `versionCode` from build-time epoch seconds, so every
rebuild is a valid upgrade; per-app "Publish" sections below predate the
script but their `cp`-based steps are superseded by `publish.sh`.

Note: when adding a brand-new served filename, Homepage (Next.js) can cache the
not-found result for a path requested before the file existed, returning `404`
even though the file is present in the container. Restart the dashboard to clear
it: `cd /home/pi/homepage && docker compose restart homepage`.

The `/home/pi/apks` mount is declared in:

```text
/home/pi/homepage/docker-compose.override.yml
```

Current source APKs for the service-backed apps:

```text
/home/pi/tts-router/android/app/build/outputs/apk/debug/app-debug.apk
/home/pi/home_config/home-agent-android/app/build/outputs/apk/debug/app-debug.apk
/home/pi/sms-gate/app/build/outputs/apk/foss/debug/sms-gate-*-foss-debug.apk   (build recipe: /home/pi/sms-gate/README.md, JDK 21, assembleFossDebug only)
```

## Shared Android Toolchain

The shared local Android toolchain is stored outside individual app repos:

```text
/home/pi/home_config/home-agent-android/.build-tools/jdk-17
/home/pi/home_config/home-agent-android/.build-tools/jdk-21
/home/pi/home_config/home-agent-android/.android-sdk
/home/pi/home_config/home-agent-android/.android-user-home
/home/pi/home_config/home-agent-android/.gradle-home
/home/pi/.android
```

Use JDK 21 for AntennaPod V2. Its Gradle config requires Java 21.

```bash
export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-21
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/.android
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
```

Use JDK 17 for Tempo unless that project is upgraded.

```bash
export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-17
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/home_config/home-agent-android/.android-user-home
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
```

## Safe Gradle Settings

Do not run broad aggregate tasks such as `assembleDebug` on this host unless
you specifically intend to build every debug flavor. On AntennaPod V2,
`assembleDebug` builds both `freeDebug` and `playDebug`, which can start enough
Java workers to put the host under memory pressure.

For homelab safety:

- Build only the needed variant.
- Use `--no-daemon` so Gradle does not leave a daemon resident.
- Use `--max-workers=1` to limit parallel Java/Gradle work.
- Prefer a systemd memory cap so a bad build fails instead of pressuring the
  whole host.

Memory-capped Gradle wrapper pattern:

```bash
systemd-run --user --scope \
  -p MemoryMax=3G \
  -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 TASK_NAME
```

If `systemd-run --user` is unavailable in the current shell, use the same
single-variant Gradle command without the scope and watch memory with `free -h`
or `htop`.

Stop any Gradle daemons after accidental daemon builds:

```bash
./gradlew --stop
```

## AntennaPod V2 Build And Publish

AntennaPod V2 is the podcast Android app being built for this pipeline.

Repo (single checkout on `develop`; the old `/home/pi/antennapod-v2` worktree was
merged into `develop` and removed in July 2026):

```text
/home/pi/antennapod
```

Application ID for debug builds:

```text
de.danoeh.antennapod.v2.debug
```

Use the normal pi user's debug keystore for AntennaPod V2. Earlier local
AntennaPod debug installs used this key; switching to the shared home-agent
debug key will cause Android to reject upgrades with a signature mismatch.

```text
/home/pi/.android/debug.keystore
```

Expected AntennaPod V2 debug signer SHA-256:

```text
9b26a7ee33539dc9045d367641a584d43158af1bb038b9672e576ec27e3b1d99
```

Build only the free debug variant:

```bash
cd /home/pi/antennapod

export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-21
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/.android
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"

systemd-run --user --scope \
  -p MemoryMax=3G \
  -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleFreeDebug
```

Build output:

```text
/home/pi/antennapod/app/build/outputs/apk/free/debug/app-free-debug.apk
```

Publish to the dashboard endpoint:

```bash
mkdir -p /home/pi/apks
cp /home/pi/antennapod/app/build/outputs/apk/free/debug/app-free-debug.apk \
  /home/pi/apks/antennapod-v2-latest.apk

sha256sum \
  /home/pi/antennapod/app/build/outputs/apk/free/debug/app-free-debug.apk \
  /home/pi/apks/antennapod-v2-latest.apk
```

Verify the homepage endpoint:

```bash
curl -I http://192.168.10.217:3000/apk/antennapod-v2-latest.apk
```

Verify the signer:

```bash
JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-21 \
PATH=/home/pi/home_config/home-agent-android/.build-tools/jdk-21/bin:$PATH \
/home/pi/home_config/home-agent-android/.android-sdk/build-tools/35.0.0/apksigner \
  verify --print-certs /home/pi/apks/antennapod-v2-latest.apk
```

The SHA-256 digest should be:

```text
9b26a7ee33539dc9045d367641a584d43158af1bb038b9672e576ec27e3b1d99
```

## Tempo Build And Publish

Tempo is a separate Android app. Use this section only when rebuilding Tempo.

Repo:

```text
/home/pi/tempo
```

Application ID:

```text
com.cappielloantonio.tempo
```

Build:

```bash
cd /home/pi/tempo

export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-17
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/home_config/home-agent-android/.android-user-home
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"

systemd-run --user --scope \
  -p MemoryMax=3G \
  -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 assembleTempoDebug
```

Build output:

```text
/home/pi/tempo/app/build/outputs/apk/tempo/debug/app-tempo-debug.apk
```

Publish:

```bash
cp /home/pi/tempo/app/build/outputs/apk/tempo/debug/app-tempo-debug.apk \
  /home/pi/apks/tempo-latest.apk

sha256sum \
  /home/pi/tempo/app/build/outputs/apk/tempo/debug/app-tempo-debug.apk \
  /home/pi/apks/tempo-latest.apk
```

## Voice Notes Build And Publish

Voice Notes is a private LAN voice-capture Android app that records, transcribes
on the GB10 ASR server, and syncs to the companion service.

Repo:

```text
/home/pi/voice-notes-android
```

Application ID:

```text
com.local.voicenotes
```

Build (JDK 17):

```bash
cd /home/pi/voice-notes-android

export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-17
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/home_config/home-agent-android/.android-user-home
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"

systemd-run --user --scope \
  -p MemoryMax=3G \
  -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleDebug
```

Build output:

```text
/home/pi/voice-notes-android/app/build/outputs/apk/debug/app-debug.apk
```

Publish:

```bash
cp /home/pi/voice-notes-android/app/build/outputs/apk/debug/app-debug.apk \
  /home/pi/apks/voice-notes-latest.apk

sha256sum \
  /home/pi/voice-notes-android/app/build/outputs/apk/debug/app-debug.apk \
  /home/pi/apks/voice-notes-latest.apk
```

## STT Keyboard Build And Publish

STT Keyboard is a system-wide voice dictation keyboard (IME). It records audio,
transcribes on the GX10 Parakeet endpoint, and offers an LLM "Clean up" pass.
See `stt-keyboard-guide.md` for architecture and behavior.

Repo:

```text
/home/pi/android-stt
```

Remote: `git@github-illuminate:bradmontierth/android-stt.git` (push with the
`github-illuminate` SSH host alias).

Application ID:

```text
com.local.androidstt
```

Build (JDK 17):

```bash
cd /home/pi/android-stt

export JAVA_HOME=/home/pi/home_config/home-agent-android/.build-tools/jdk-17
export ANDROID_HOME=/home/pi/home_config/home-agent-android/.android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME=/home/pi/home_config/home-agent-android/.android-user-home
export GRADLE_USER_HOME=/home/pi/home_config/home-agent-android/.gradle-home
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"

systemd-run --user --scope \
  -p MemoryMax=3G \
  -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleDebug
```

Build output:

```text
/home/pi/android-stt/app/build/outputs/apk/debug/app-debug.apk
```

Publish:

```bash
cp /home/pi/android-stt/app/build/outputs/apk/debug/app-debug.apk \
  /home/pi/apks/android-stt-latest.apk

sha256sum \
  /home/pi/android-stt/app/build/outputs/apk/debug/app-debug.apk \
  /home/pi/apks/android-stt-latest.apk
```

## EV Planner Build And Publish

EV Planner is a WebView shell around the trip planner on `:8799`. It finds the
server (home Wi-Fi, then Tailscale), keeps a copy of the page so the last plan
opens with no signal, and holds the page's state natively (`window.EVP`).
It targets SDK 35 on purpose: targeting 37+ needs `ACCESS_LOCAL_NETWORK`.

Repo: `/home/pi/ev-planner/android` (application ID `com.local.evplanner`, JDK 17,
same environment block as STT Keyboard).

```bash
cd /home/pi/ev-planner/android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleDebug
/home/pi/fdroid/publish.sh app/build/outputs/apk/debug/app-debug.apk ev-planner-latest.apk
```

Page changes need no rebuild: the app loads `planner/index.html` from the server.

A brand-new app also needs `/home/pi/fdroid/metadata/<applicationId>.yml`
(copy an existing one) before `publish.sh`; without it `fdroid update` logs
"Ignoring package without metadata" and the app never reaches the index.

## Lookout Build And Publish

Lookout is a WebView shell around the camera viewer (`http://lookout.lan:8805`, the
Optiplex). It tries `lookout.lan` then `192.168.10.49`, lets media play without a tap,
keeps the screen on, drives Back through the page (`window.lookoutBack`), and runs a
media foreground service ("Lookout is listening", Stop action) when the page's
"Listen in background" setting is on. Targets SDK 35 like EV Planner.

Repo: `/home/pi/lookout/android` (application ID `com.local.lookout`, JDK 17, same
environment block as STT Keyboard). F-Droid metadata: `/home/pi/fdroid/metadata/com.local.lookout.yml`.

```bash
cd /home/pi/lookout/android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleDebug
/home/pi/fdroid/publish.sh app/build/outputs/apk/debug/app-debug.apk lookout-latest.apk
```

Page changes need no rebuild: the app loads the live page from the server.

## Dashboards (Grafana Mobile) Build And Publish

Dashboards is a WebView shell around the Grafana Mobile viewer on `:8800`
(`grafana-mobile-guide.md`). Back peels the page's layers via `window.gmBack()`
then goes to the previous dashboard; pull-to-refresh calls `window.gmRefresh()`;
WebView zoom is off so the charts' pinch-to-zoom works. Targets SDK 35.

Repo: `/home/pi/grafana-mobile-android` (application ID `com.local.grafanamobile`, JDK 17,
same environment block as STT Keyboard). F-Droid metadata: `/home/pi/fdroid/metadata/com.local.grafanamobile.yml`.

```bash
cd /home/pi/grafana-mobile-android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleDebug
/home/pi/fdroid/publish.sh app/build/outputs/apk/debug/app-debug.apk grafana-mobile-latest.apk
```

Page changes need no rebuild: the app loads the live page from the server.

## Nanny Payroll Build And Publish

Nanny Payroll is a WebView shell around `https://payroll.rooflinehouse.com` (home
Wi-Fi or WireGuard only). Source: `/home/pi/nanny-app/android` (application ID
`com.local.nannypayroll`, JDK 17, same environment block as STT Keyboard, targets
SDK 35). Publish the release build, never the debug one, because a debug build lets
a computer on USB read the signed-in session.

```bash
cd /home/pi/nanny-app/android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleRelease
/home/pi/fdroid/publish.sh app/build/outputs/apk/release/app-release.apk nanny-payroll-latest.apk
```

Page changes need no rebuild: the app loads the live page from the server.

## Roaster Build And Publish

Roaster is a WebView shell around the coffee-roaster page on `:8806`. Screen stays
on while visible, Back walks WebView history, the page's bag-photo file input gets
a camera-or-gallery chooser (CAMERA asked at first use, FileProvider in
`cache/photos`), and a Retry screen shows when the Beelink is unreachable.
Targets SDK 35. Builds the **release** variant (signed with the shared key above,
lintVital off) — note the different output path.

Repo: `/home/pi/roaster-android` (application ID `com.local.roaster`, JDK 17, same
environment block as STT Keyboard; local git only, no remote). F-Droid metadata:
`/home/pi/fdroid/metadata/com.local.roaster.yml`.

```bash
cd /home/pi/roaster-android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleRelease
/home/pi/fdroid/publish.sh app/build/outputs/apk/release/app-release.apk roaster-latest.apk
```

Page changes need no rebuild: the app loads the live page from the server.

## Labels (MakeID Printer) Build And Publish

Labels is a native app (no WebView) that prints on the MakeID S1 Pro label printer
over BLE, replacing the vendor "MakeID Label" app. Protocol and Python driver live
beside it (`/home/pi/makeid-printer/PROTOCOL.md`, `makeid.py`). Targets SDK 35.
Builds the **release** variant like Roaster.

Repo: `/home/pi/makeid-printer/android` (application ID `com.local.labelprinter`, JDK 17,
same environment block as STT Keyboard; local git only, no remote). F-Droid metadata:
`/home/pi/fdroid/metadata/com.local.labelprinter.yml`.

```bash
cd /home/pi/makeid-printer/android
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=1G \
  ./gradlew --no-daemon --max-workers=1 :app:assembleRelease
/home/pi/fdroid/publish.sh app/build/outputs/apk/release/app-release.apk labels-latest.apk
```

## Signing Keys

Android upgrades require the new APK to have the same application ID and signer
certificate as the installed APK.

The shared debug keystore is:

```text
/home/pi/home_config/home-agent-android/.android-user-home/debug.keystore
```

Do not delete, regenerate, or replace this keystore for internal debug builds
that are expected to upgrade in place.

Known Tempo signer SHA-256:

```text
9d629274f5119770ef5f106b23ca3467f9df5c713ea2b9772942b91eccb31b6b
```

Tempo reads its signing config from:

```text
/home/pi/tempo/local.properties
```

Expected Tempo signing entries:

```text
sdk.dir=/home/pi/home_config/home-agent-android/.android-sdk
tempo.debug.storeFile=/home/pi/home_config/home-agent-android/.android-user-home/debug.keystore
tempo.debug.storePassword=android
tempo.debug.keyAlias=androiddebugkey
tempo.debug.keyPassword=android
```
