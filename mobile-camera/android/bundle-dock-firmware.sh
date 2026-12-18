#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
branch=main
simulation=false
flash_size=16M
case "${1:-}" in
    "") ;;
    --simulation)
        branch=feature/dock-v9-simulation
        simulation=true
        flash_size=4M
        ;;
    *) echo "Usage: $0 [--simulation]" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
    echo "Usage: $0 [--simulation]" >&2
    exit 2
fi

mkdir -p "$HOME/soundlive-firmware-build"
tmp=$(mktemp -d "$HOME/soundlive-firmware-build/build.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
git clone --quiet --depth 1 --branch "$branch" https://github.com/NovalysDev/socle-portefeuille.git "$tmp/source"
revision=$(git -C "$tmp/source" rev-parse HEAD)
sketch="$tmp/source/arduino/dock_s21fe/dock_s21fe.ino"
echo "Firmware Git : $revision"
test -f "$sketch" || { echo "Sketch absent du dépôt"; exit 1; }
grep -Fq "constexpr bool SIMULATION_MODE = $simulation;" "$(dirname "$sketch")/config.h" ||
    { echo "Le mode simulation du firmware ne correspond pas à la compilation demandée"; exit 1; }
version=$(sed -n 's/.*reply("VERSION \([0-9][0-9]*\) USB_OTA").*/\1/p' "$sketch")
test -n "$version"
command -v arduino-cli >/dev/null || { echo "Installer arduino-cli et le core ESP32 3.3.12"; exit 1; }
arduino-cli compile --fqbn "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,FlashSize=$flash_size,PartitionScheme=default" --output-dir "$tmp/build" "$sketch"
mkdir -p app/src/main/assets
install -m 644 "$tmp/build/dock_s21fe.ino.bin" app/src/main/assets/dock_s21fe.ino.bin
printf '%s\n%s\n%s\n' "$version" "$(md5sum app/src/main/assets/dock_s21fe.ino.bin | cut -d' ' -f1)" "$revision" > app/src/main/assets/dock-firmware.txt
echo "Firmware V$version intégré aux assets Android (simulation=$simulation)"
