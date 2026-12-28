#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source_dir="$(cd ../../esp32/dock_s21fe && pwd)"
out="${1:-$PWD/app/src/main/assets}"
commit=55019406fd3090c7d86cabd6f9bcff67cb568444
fqbn='esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,FlashSize=16M,PartitionScheme=default'
command -v arduino-cli >/dev/null || { echo "Installer arduino-cli et le core ESP32 3.3.12"; exit 1; }
arduino-cli core list | grep -Eq '^esp32:esp32[[:space:]]+3\.3\.12([[:space:]]|$)' || {
  echo "Installer le core ESP32 3.3.12 avec arduino-cli core install esp32:esp32@3.3.12 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json"
  exit 1
}
grep -Eq 'constexpr bool SIMULATION_MODE = false;' "$source_dir/config.h"
grep -Eq 'constexpr bool CALIBRATION_CONFIRMED = false;' "$source_dir/config.h"
version=$(sed -n 's/.*reply("VERSION \([0-9][0-9]*\) USB_OTA").*/\1/p' "$source_dir/dock_s21fe.ino")
test "$version" = 14
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
arduino-cli compile --fqbn "$fqbn" --output-dir "$tmp" "$source_dir"
image="$tmp/dock_s21fe.ino.bin"
test -s "$image"
test "$(od -An -tx1 -N1 "$image" | tr -d '[:space:]')" = e9
mkdir -p "$out"
install -m 644 "$image" "$out/dock_s21fe.ino.bin"
printf '%s\n%s\n%s\n%s\n' "$version" "$(md5sum "$image" | cut -d' ' -f1)" "$commit" 'PRODUCTION_UNCALIBRATED' > "$out/dock-firmware.txt"
echo "Firmware ESP32 V$version intégré — Git : $commit"
