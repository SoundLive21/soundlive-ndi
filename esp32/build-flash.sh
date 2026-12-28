#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-build}"
if [[ "$mode" != build && "$mode" != flash ]]; then
  echo "Usage : $0 build | flash /dev/ttyACM0" >&2
  exit 2
fi
command -v arduino-cli >/dev/null || { echo "Arduino CLI absent"; exit 1; }
arduino-cli core list | grep -Eq '^esp32:esp32[[:space:]]+3\.3\.12([[:space:]]|$)' || {
  echo "Installer le core esp32:esp32@3.3.12 (voir README)."; exit 1;
}
fqbn='esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,FlashSize=16M,PartitionScheme=default'
mkdir -p build
arduino-cli compile --fqbn "$fqbn" --output-dir "$PWD/build" "$PWD/dock_s21fe"
test -s build/dock_s21fe.ino.bin
echo "Firmware compilé : $PWD/build/dock_s21fe.ino.bin"
if [[ "$mode" == flash ]]; then
  port="${2:-}"
  [[ -n "$port" && -c "$port" && -r "$port" && -w "$port" ]] || { echo "Port série absent ou non autorisé (groupe dialout) : $port"; exit 1; }
  read -r -p "Moteurs hors tension et plateau soutenu ? Saisir OUI pour flasher : " confirmation
  [[ "$confirmation" == OUI ]] || { echo "Téléversement annulé."; exit 1; }
  arduino-cli upload --port "$port" --fqbn "$fqbn" --input-dir "$PWD/build" "$PWD/dock_s21fe"
  echo "Téléversement terminé. Redémarrer normalement et vérifier VERSION / STATUS."
fi
