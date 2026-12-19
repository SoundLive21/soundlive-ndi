#!/usr/bin/env bash
set -euo pipefail

name=soundlive-ndi-multiview
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source="$root/$name/bin/64bit/$name.so"
mode=native
uninstall=false
for arg in "$@"; do
    case "$arg" in
      --native) mode=native ;;
      --flatpak) mode=flatpak ;;
      --uninstall) uninstall=true ;;
      *) echo "Usage: bash install-ubuntu-obs33.sh [--native|--flatpak] [--uninstall]" >&2; exit 2 ;;
    esac
done

if pgrep -x obs >/dev/null 2>&1 || pgrep -x obs-studio >/dev/null 2>&1; then
    echo "Fermez OBS avant toute installation." >&2; exit 1
fi
if [[ "$mode" == flatpak ]]; then
    command -v flatpak >/dev/null && flatpak info com.obsproject.Studio >/dev/null || {
        echo "OBS Flatpak introuvable." >&2; exit 1; }
    base="$HOME/.var/app/com.obsproject.Studio"
    dest="$base/data/obs-studio/plugins/$name"
    legacy="$base/config/obs-studio/plugins/$name/bin/64bit/$name.so"
else
    dest="${XDG_DATA_HOME:-$HOME/.local/share}/obs-studio/plugins/$name"
    legacy="${XDG_CONFIG_HOME:-$HOME/.config}/obs-studio/plugins/$name/bin/64bit/$name.so"
    if ! command -v obs >/dev/null; then
        echo "OBS natif introuvable. Pour OBS Flatpak, utilisez --flatpak." >&2; exit 1
    fi
    if [[ "$(command -v obs)" == /snap/* ]]; then
        echo "OBS Snap non pris en charge." >&2; exit 1
    fi
fi
if $uninstall; then
    rm -f -- "$dest/$name.so" "$legacy"
    echo "Multiview désinstallé."; exit 0
fi
[[ "$(uname -m)" == x86_64 ]] || { echo "Artefact x64 uniquement." >&2; exit 1; }
[[ -f "$source" ]] || { echo "Décompressez l'archive complète." >&2; exit 1; }
if [[ "$mode" == flatpak ]]; then
    # The binary is built natively. Verify dynamic dependencies in the actual
    # Flatpak runtime before installing it; runtime compatibility still needs testing.
    version="$(flatpak run --command=obs com.obsproject.Studio --version)"
else
    version="$(obs --version)"
fi
[[ "$version" =~ (^|[^0-9])33\. ]] || {
    echo "Ce paquet est compilé pour OBS 33. Version détectée : $version" >&2; exit 1; }

mkdir -p -- "$dest/data"
if [[ "$mode" == native ]]; then
    deps="$(ldd "$source" 2>&1)" || { echo "$deps" >&2; exit 1; }
    if grep -Eq 'not found|version .* not found' <<< "$deps"; then
        echo "Bibliothèques incompatibles ou manquantes :" >&2
        echo "$deps" >&2; exit 1
    fi
else
    checkfile="$dest/.multiview-check.so"
    install -m 755 -- "$source" "$checkfile"
    trap 'rm -f -- "$checkfile"' EXIT
    deps="$(flatpak run --command=sh com.obsproject.Studio -c 'ldd "$1"' sh "$checkfile" 2>&1)" || {
        echo "$deps" >&2; exit 1; }
    if grep -Eq 'not found|version .* not found' <<< "$deps"; then
        echo "Le binaire natif n'est pas compatible avec le runtime Flatpak :" >&2
        echo "$deps" >&2; exit 1
    fi
    rm -f -- "$checkfile"; trap - EXIT
    echo "Dépendances Flatpak vérifiées. Essai réel du chargement nécessaire."
fi
install -m 755 -- "$source" "$dest/$name.so"
if [[ -f "$root/$name/data/manifest.json" ]]; then
    install -m 644 -- "$root/$name/data/manifest.json" "$dest/data/manifest.json"
fi
# Avoid loading the earlier OBS 32 copy from the legacy path; preserve it.
if [[ -f "$legacy" ]]; then
    mv -- "$legacy" "$legacy.obs32-backup"
fi
echo "Installé : $dest/$name.so"
echo "Relancez OBS normalement (pas en mode sans échec). Outils > SoundLive NDI Multiview."
