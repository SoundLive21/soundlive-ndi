#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/soundlive-firmware-build"
tmp=$(mktemp -d "$HOME/soundlive-firmware-build/build.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
git clone --quiet --depth 1 --branch main https://github.com/NovalysDev/socle-portefeuille.git "$tmp/source"
echo "Firmware Git : $(git -C "$tmp/source" rev-parse HEAD)"
grep -Eq "constexpr bool SIMULATION_MODE = false;" "$tmp/source/arduino/dock_s21fe/config.h" || { echo "Firmware V4 réel attendu"; exit 1; }
test -f "$tmp/source/arduino/dock_s21fe/dock_s21fe.ino" || { echo "Sketch absent du dépôt"; exit 1; }
command -v arduino-cli >/dev/null || { echo "Installer arduino-cli et le core ESP32 3.3.12"; exit 1; }
arduino-cli compile --fqbn 'esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=cdc,FlashSize=16M,PartitionScheme=default' --output-dir "$tmp/build" "$tmp/source/arduino/dock_s21fe/dock_s21fe.ino"
mkdir -p app/src/main/assets
install -m 644 "$tmp/build/dock_s21fe.ino.bin" app/src/main/assets/dock_s21fe.ino.bin
echo "Firmware réel intégré aux assets Android"
version=$(sed -n 's/.*reply("VERSION \([0-9][0-9]*\) USB_OTA").*/\1/p' "$tmp/source/arduino/dock_s21fe/dock_s21fe.ino")
test -n "$version"
printf '%s\n%s\n%s\n' "$version" "$(md5sum app/src/main/assets/dock_s21fe.ino.bin | cut -d' ' -f1)" "$(git -C "$tmp/source" rev-parse HEAD)" > app/src/main/assets/dock-firmware.txt
