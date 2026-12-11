# Build image for the Immich Android fork (immich-app/immich#33090 workaround).
# Toolchain only; caches + Android SDK live in the docker volume `immich-fork-cache`,
# source is bind-mounted. Remove everything with: docker rmi immich-fork-build && docker volume rm immich-fork-cache
FROM ubuntu:24.04
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git unzip xz-utils zip patch file \
      build-essential pkg-config clang libclang-dev cmake ninja-build libglu1-mesa python3 \
    && rm -rf /var/lib/apt/lists/*
# Run as uid 1000 so files written to the bind-mounted source stay owned by pi.
RUN (userdel -r ubuntu 2>/dev/null || true) && useradd -m -u 1000 -s /bin/bash builder
RUN curl -fsSL https://mise.run | MISE_INSTALL_PATH=/usr/local/bin/mise MISE_VERSION=v2026.12.6 sh
USER builder
ENV HOME=/home/builder \
    MISE_DATA_DIR=/home/builder/.local/share/mise \
    CARGO_HOME=/home/builder/.cargo RUSTUP_HOME=/home/builder/.rustup \
    PATH=/home/builder/.local/share/mise/shims:/home/builder/.cargo/bin:/usr/local/bin:/usr/bin:/bin
# Versions pinned to immich v3.4.2's mise.toml files.
RUN mise use -g java@21.0.2 node@24.22.1 "aqua:flutter/flutter@3.47.2" "npm:@openapitools/openapi-generator-cli@2.42.0" \
    && mise reshim
# Rust per native/crates/native_core_ffi/rust-toolchain.toml, Android arm64 target only.
RUN curl -fsSL https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal \
      --default-toolchain 1.99.1 --target aarch64-linux-android
RUN flutter --version && flutter config --no-analytics --no-cli-animations >/dev/null
WORKDIR /src
