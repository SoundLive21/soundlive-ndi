#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/.cache/soundlive-firmware"
tmp=$(mktemp -d "$HOME/.cache/soundlive-firmware/build.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
git clone --quiet --depth 1 --branch main https://github.com/NovalysDev/socle-portefeuille.git "$tmp/source"
echo "Firmware Git : $(git -C "$tmp/source" rev-parse HEAD)"
grep -Eq "constexpr bool SIMULATION_MODE = true;" "$tmp/source/arduino/dock_s21fe/config.h" || { echo "Firmware non simulation : intégration refusée"; exit 1; }
test -f "$tmp/source/arduino/dock_s21fe/dock_s21fe.ino" || { echo "Sketch absent du dépôt"; exit 1; }
command -v arduino-cli >/dev/null || { echo "Installer arduino-cli et le core ESP32 3.3.12"; exit 1; }
arduino-cli compile --fqbn 'esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,FlashSize=16M,PartitionScheme=default' --output-dir "$tmp/build" "$tmp/source/arduino/dock_s21fe/dock_s21fe.ino"
mkdir -p app/src/main/assets
install -m 644 "$tmp/build/dock_s21fe.ino.bin" app/src/main/assets/dock_s21fe.ino.bin
echo "Firmware simulation intégré aux assets Android"
