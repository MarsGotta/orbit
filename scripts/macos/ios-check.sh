#!/usr/bin/env bash
# Compile the shared Rust crates and Swift modules for iOS; installs no tools or targets.
set -euo pipefail

if [[ "$(uname -s)" != Darwin ]]; then
  printf '::error::ios-check.sh requires macOS with the iPhoneOS SDK.\n' >&2
  exit 1
fi

orbit_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$orbit_root"
orbit_channel="$(awk -F '"' '/^[[:space:]]*channel[[:space:]]*=/ { print $2; exit }' rust-toolchain.toml)"
if [[ -z "$orbit_channel" ]]; then
  printf '::error::rust-toolchain.toml pins no Rust channel.\n' >&2
  exit 1
fi
orbit_toolchain="$orbit_channel-aarch64-apple-darwin"
export RUSTUP_AUTO_INSTALL=0
orbit_targets="$(rustup target list --installed --toolchain "$orbit_toolchain")"
if ! grep -qx 'aarch64-apple-ios' <<< "$orbit_targets"; then
  printf '::error::aarch64-apple-ios is missing from %s. Run:\n' "$orbit_toolchain" >&2
  printf 'rustup target add --toolchain %s aarch64-apple-ios aarch64-apple-ios-sim\n' \
    "$orbit_toolchain" >&2
  exit 1
fi

printf 'iOS check: Rust shared crates (default features)\n'
rustup run "$orbit_toolchain" cargo check --locked --target aarch64-apple-ios \
  -p orbit-core -p orbit-store -p orbit-ipc -p orbit-hub-client \
  -p orbit-daemon -p orbit-app-core

# Separate invocations keep a package's dependencies from enabling the other's defaults.
for orbit_crate in orbit-app-core orbit-daemon; do
  printf 'iOS check: Rust %s (no default features)\n' "$orbit_crate"
  rustup run "$orbit_toolchain" cargo check --locked --target aarch64-apple-ios \
    -p "$orbit_crate" --no-default-features
done

orbit_sdk="$(xcrun --sdk iphoneos --show-sdk-path)"
if [[ "$orbit_sdk" != /* || ! -d "$orbit_sdk" ]]; then
  printf '::error::xcrun names no available iPhoneOS SDK directory.\n' >&2
  exit 1
fi
for orbit_module in OrbitNativeProtocol OrbitNativeState OrbitNativeCalendar; do
  printf 'iOS check: Swift %s\n' "$orbit_module"
  swift build --package-path "$orbit_root/native/macos" \
    --scratch-path "$orbit_root/target/ios-swift" \
    --target "$orbit_module" --triple arm64-apple-ios18.0 --sdk "$orbit_sdk"
done
