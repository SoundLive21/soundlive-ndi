#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID != 0 ]]; then echo "Utilise sudo."; exit 1; fi
name=soundlive-ndi-emetteur
dir=/opt/soundlive-ndi-emetteur
if [[ ${1:-} == --desinstaller ]]; then
  systemctl disable --now "$name.service" || true
  rm -f "/etc/systemd/system/$name.service"
  rm -rf "$dir"
  systemctl daemon-reload
  exit 0
fi
command -v python3 >/dev/null
command -v ip >/dev/null || { echo "Installe iproute2."; exit 1; }
command -v ssh-keygen >/dev/null || { echo "Installe openssh-client pour vérifier les mises à jour signées."; exit 1; }
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
upgrade=false
was_active=false
if [[ ${1:-} == --mettre-a-jour ]]; then
  [[ -f "$dir/config.json" ]] || { echo "Agent non installé."; exit 1; }
  upgrade=true
  if systemctl is-active --quiet "$name.service"; then was_active=true; fi
  systemctl stop "$name.service"
fi
if ! $upgrade; then
read -rp "Adresse de la régie (ex. https://192.168.56.1:8766 ou http://192.168.56.1:8765) : " server
read -rp "Nom du PC émetteur annoncé par NDI : " host
read -rsp "Jeton individuel de la régie : " token; echo
umask 077
install -d -m 700 "$dir"
SOUNDLIVE_SERVER="$server" SOUNDLIVE_HOST="$host" SOUNDLIVE_TOKEN="$token" python3 - "$dir/config.json" <<'PY'
import json, os, sys, re
from pathlib import Path
token=os.environ["SOUNDLIVE_TOKEN"]
if not re.fullmatch(r"[0-9a-f]{64}",token): raise SystemExit("Jeton invalide.")
Path(sys.argv[1]).write_text(json.dumps({"server":os.environ["SOUNDLIVE_SERVER"],"host":os.environ["SOUNDLIVE_HOST"],"token":token}),encoding="utf-8")
PY
unset token
fi
umask 077
install -d -m 700 "$dir"
install -m 600 "$src/commun.py" "$src/agent-emetteur.py" "$src/diagnostic.py" "$src/agent_update.py" "$src/versions_regie.py" "$src/mise_a_jour.py" "$dir/"
cat > "/etc/systemd/system/$name.service" <<'UNIT'
[Unit]
Description=SoundLive NDI - Agent emetteur
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/soundlive-ndi-emetteur/agent-emetteur.py --config /opt/soundlive-ndi-emetteur/config.json
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/opt/soundlive-ndi-emetteur
ProtectHome=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl disable "$name.service"
if $was_active; then systemctl start "$name.service"; echo "Agent mis à jour et redémarré."; else systemctl stop "$name.service"; echo "Agent installé, arrêté. Démarrer : sudo systemctl start $name.service"; fi
echo "Arrêter : sudo systemctl stop $name.service"
