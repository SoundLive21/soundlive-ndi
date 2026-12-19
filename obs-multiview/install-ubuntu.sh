#!/usr/bin/env bash
set -euo pipefail

if pgrep -x obs >/dev/null 2>&1 || pgrep -x obs-studio >/dev/null 2>&1; then
    echo "Fermez OBS avant d'installer ou désinstaller le module." >&2
    exit 1
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
name=soundlive-ndi-multiview
dest="${XDG_CONFIG_HOME:-$HOME/.config}/obs-studio/plugins/$name"
source="$root/$name/bin/64bit/$name.so"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f -- "$dest/bin/64bit/$name.so"
    echo "SoundLive NDI Multiview désinstallé."
    exit 0
fi
if [[ ! -f "$source" ]]; then
    echo "Fichier .so absent. Décompressez l'artefact Ubuntu complet." >&2
    exit 1
fi
if [[ "$(uname -m)" != x86_64 ]]; then
    echo "Cet artefact nécessite Linux x86_64." >&2
    exit 1
fi
mkdir -p -- "$dest/bin/64bit" "$dest/data"
install -m 755 -- "$source" "$dest/bin/64bit/$name.so"
echo "SoundLive NDI Multiview installé. Ouvrez OBS > Outils > SoundLive NDI Multiview."
