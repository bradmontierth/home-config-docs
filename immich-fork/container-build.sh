#!/usr/bin/env bash
# Runs INSIDE the immich-fork-build container. Source at /src, caches at /cache.
set -euo pipefail
export ANDROID_HOME=/cache/android-sdk ANDROID_SDK_ROOT=/cache/android-sdk
export GRADLE_USER_HOME=/cache/gradle PUB_CACHE=/cache/pub
export RUSTUP_TOOLCHAIN=1.99.1   # ignore rust-toolchain.toml's iOS/Windows targets
export MISE_IGNORED_CONFIG_PATHS=/src   # use the image's pinned tools, not the repo's mise.toml files
export PATH="$PATH:/usr/sbin:/sbin"   # ffigen runs `ldconfig -p` to find libclang
export GRADLE_OPTS="-Dorg.gradle.parallel=false -Dorg.gradle.workers.max=2"
step() { echo; echo "=== $(date +%T) $*"; }

# Signing key (read-only mount from cecret_lake); removed from the source tree on exit.
KEY=/src/mobile/android/key.jks
cp /secrets/key.jks "$KEY"; trap 'rm -f "$KEY"' EXIT
set -a; . /secrets/signing.env; set +a

step "Android SDK"
if [ ! -x "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" ]; then
  mkdir -p "$ANDROID_HOME/cmdline-tools"; cp -r /seed/cmdline-tools/latest "$ANDROID_HOME/cmdline-tools/"
fi
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH"
FLUTTER_ROOT=$(dirname "$(dirname "$(readlink -f "$(mise which flutter)")")")
NDK=$(grep -rhoP 'ndkVersion\s*(:\s*String)?\s*=\s*"\K[0-9.]+' "$FLUTTER_ROOT/packages/flutter_tools/gradle/src" | head -1)
echo "NDK $NDK"
yes | sdkmanager --licenses >/dev/null || true
sdkmanager --install "platform-tools" "ndk;$NDK" >/dev/null
flutter config --android-sdk "$ANDROID_HOME" >/dev/null

step "OpenAPI Dart client"
(cd /src/open-api && bash bin/generate-dart-sdk.sh)

step "pub get"
cd /src/mobile
flutter pub get
node scripts/build_runner_patch.mjs

step "pigeon"
for f in pigeon/*.dart; do dart run pigeon --input "$f"; done

step "translations"
dart run easy_localization:generate -S ../i18n
dart run bin/generate_keys.dart

step "native core bindings"
(cd /src/native/native_core && cargo build -p native_core_ffi && flutter pub get && dart run ffigen --config ffigen.yaml)

step "drift migrations"
dart run drift_dev make-migrations

step "build_runner"
dart run build_runner build --delete-conflicting-outputs

step "APK (release, arm64)"
flutter build apk --release --target-platform android-arm64
ls -la build/app/outputs/flutter-apk/
