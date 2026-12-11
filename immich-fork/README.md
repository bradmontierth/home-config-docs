# Immich Android fork (memory-leak workaround)

Temporary fork of the Immich Android app until upstream fixes
[immich-app/immich#33090](https://github.com/immich-app/immich/issues/33090): the background
backup process creates a new Flutter engine per run and never releases the memory (~60-70 MB/h),
filling swap and lagging the whole phone. Found with [pixel-monitor](../pixel-monitor/README.md).

## The change

Three small commits, `patches/000*.patch` (branch `fork/exit-idle-background-process` in
`/home/pi/immich-fork`, based on tag `v3.4.2`): 3 s after a background run completes, if the app UI
is not on screen, no other background worker is active and no WorkManager work is RUNNING (e.g.
upload tasks), the process kills itself. Nothing touches sync, upload or deletion code.

Lessons from testing on the Pixel (2026-12-10/11):
- The delay must be < ~10 s: Android freezes a cached process ~10 s after its work ends.
- "UI engine attached" is the wrong test: after opening the app and pressing Home the UI engine
  stays attached for hours. Use the BackgroundWorkerPreferences lock (UI on screen) instead.
- The self-kill is recorded as SIGNALED, so WorkManager does not treat it as a force stop and the
  next photo cold-starts and uploads (verified). **Swiping Immich away from recents** is recorded
  as USER_REQUESTED; WorkManager then reschedules everything on the next start and the photo that
  woke it is missed until the next one (upstream behaviour, Play build too). Don't swipe it away.

## Build

```bash
/home/pi/home_config/immich-fork/build.sh
# APK: /home/pi/immich-fork/mobile/build/app/outputs/flutter-apk/app-release.apk
# installed copy kept in /home/pi/immich-fork-build/apks/ (v3 = installed 2026-12-11)
# update the phone in place (keeps login): adb install -r <apk>
```

Everything runs in the `immich-fork-build` Docker image (Flutter 3.47.2, Rust 1.99.1 arm64-android,
Java 21, Node 24, openapi-generator — pinned to v3.4.2's mise.toml), capped at 2 CPUs / 10 GB.
Caches and the Android SDK/NDK live in the docker volume `immich-fork-cache`. Nothing is installed
on the host. Remove it all with:

```bash
docker rmi immich-fork-build && docker volume rm immich-fork-cache
```

Signing key: `/home/pi/cecret_lake/immich_fork/key.jks` + `signing.env` (alias `immich-fork`,
SHA-256 `CB:78:19:1D:...:D1:D1:70`). It is copied into the source tree only during a build and
deleted after. **Losing it means fork updates can't install over the current fork.**

## Updating to a new Immich release

```bash
cd /home/pi/immich-fork && git fetch --depth 1 origin tag vX.Y.Z && git checkout -b fork/vX.Y.Z vX.Y.Z \
  && git am /home/pi/home_config/immich-fork/patches/000*.patch
```
Then bump the Flutter/Rust pins in the Dockerfile to match that tag's `mobile/mise.toml` and
`native/crates/native_core_ffi/rust-toolchain.toml`, and rebuild.

## Going back to the Play Store version

When #33090 is fixed upstream: uninstall the fork, install Immich from the Play Store, sign in.
The signatures differ, so the Play version can't install over the fork.

## Safety net taken before switching (2026-12-10)

`/home/pi/immich-fork-snapshots/`: full asset list (23,806 rows, ids + checksums), summary counts,
and a full `pg_dump` of the Immich DB, with SHA256SUMS. Restic snapshot `6151999d` (2026-12-10 04:30)
covers the photo library.
