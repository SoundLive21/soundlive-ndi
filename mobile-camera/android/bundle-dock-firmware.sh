#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git clone --quiet https://github.com/NovalysDev/socle-portefeuille.git "$tmp/source"
git -C "$tmp/source" checkout --quiet f2df0ba2b441d757375cfb0e9aff1dda21281bcb
command -v arduino-cli >/dev/null || { echo "Installer arduino-cli et le core ESP32 3.3.12"; exit 1; }
arduino-cli compile --fqbn 'esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,FlashSize=16M,PartitionScheme=default' --output-dir "$tmp/build" "$tmp/source/arduino/dock_s21fe"
mkdir -p app/src/main/assets
install -m 644 "$tmp/build/dock_s21fe.ino.bin" app/src/main/assets/dock_s21fe.ino.bin
echo "Firmware simulation intégré aux assets Android"
