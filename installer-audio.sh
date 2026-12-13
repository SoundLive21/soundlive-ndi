#!/usr/bin/env bash
# SoundLive Audio — lecteur Raspberry Pi / Debian sans serveur graphique.
set -euo pipefail
if (( EUID == 0 )); then
    echo "Exécute ce script avec le compte du lecteur, sans sudo devant bash."
    exit 1
fi
fingerprint=""
if [[ ${1:-} == --empreinte-regie ]]; then
    fingerprint=${2:-}
    if [[ ! $fingerprint =~ ^[a-f0-9]{64}$ ]]; then
        echo "Empreinte invalide : utilise la commande générée par la régie." >&2
        exit 2
    fi
    shift 2
fi
if [[ $# -ne 2 && ! ( $# -eq 1 && $1 == --mettre-a-jour ) ]]; then
    echo "Usage : bash installer-audio.sh [--empreinte-regie EMPREINTE] http://IP_REGIE:8765 CODE"
    echo "Mise à jour d’un lecteur associé : bash installer-audio.sh --mettre-a-jour"
    exit 1
fi
here=$(cd -- "$(dirname -- "$0")" && pwd)
source "$here/installation-lecteur-linux.sh"
app=$(player_directory "$HOME/.local/share")
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}"
if [[ $1 == --mettre-a-jour && ! -r "$config_dir/soundlive-ndi/association.json" ]]; then
    echo "Association introuvable. Utilise un code d’association."
    exit 1
fi
sudo apt update
sudo apt install -y python3 python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-tools \
    gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-ugly gstreamer1.0-libav gstreamer1.0-alsa gstreamer1.0-pulseaudio \
    pipewire-audio wireplumber pulseaudio-utils libspa-0.2-bluetooth bluez openssh-client
sudo loginctl enable-linger "$(id -un)"
sudo usermod -aG audio "$(id -un)"
sudo systemctl enable --now bluetooth.service
# Autorise le compte audio dédié à utiliser le Bluetooth sans session graphique.
if wireplumber --version 2>&1 | grep -Eq '(^| )0\.[5-9][0-9]*\.'; then
    mkdir -p "$config_dir/wireplumber/wireplumber.conf.d"
    printf '%s\n' 'wireplumber.profiles = { main = { monitor.bluez.seat-monitoring = disabled } }' > "$config_dir/wireplumber/wireplumber.conf.d/90-soundlive-audio.conf"
else
    mkdir -p "$config_dir/wireplumber/bluetooth.lua.d"
    printf '%s\n' 'bluez_monitor.properties["with-logind"] = false' > "$config_dir/wireplumber/bluetooth.lua.d/90-soundlive-audio.lua"
fi
mkdir -p "$app" "$config_dir/systemd/user"
systemctl --user stop soundlive-audio.service 2>/dev/null || true
# Éviter la concurrence avec une session graphique : le lecteur devient audio seul.
if [[ -f "$config_dir/autostart/ndi-ecran.desktop" ]]; then
    mv "$config_dir/autostart/ndi-ecran.desktop" "$config_dir/autostart/ndi-ecran.desktop.audio-disabled"
fi
if [[ $1 != --mettre-a-jour ]]; then
    if [[ -n $fingerprint ]]; then
        keys_dir=$(mktemp -d)
        trap 'rm -rf -- "$keys_dir"' EXIT
        /usr/bin/python3 "$here/installation_lecteur.py" "$1" "$fingerprint" "$keys_dir"
        install -m 644 "$keys_dir/regie-update.pub" "$app/regie-update.pub"
        rm -rf -- "$keys_dir"
        trap - EXIT
    fi
    SOUNDLIVE_AUDIO_ONLY=1 /usr/bin/python3 "$here/ecran.py" associer "$1" "$2"
    configure_reader_time "$1" || echo "NTP à configurer si nécessaire." >&2
fi
install -m 644 "$here/commun.py" "$here/diagnostic.py" "$here/mise_a_jour.py" "$here/ecran.py" "$here/lancer-client.py" "$app/"
if [[ -z $fingerprint && -r "$here/regie-update.pub" ]]; then
    install -m 644 "$here/regie-update.pub" "$app/"
elif [[ ! -r "$app/regie-update.pub" ]]; then
    echo "Copie la clé publique regie-update.pub de TA régie dans ce kit pour les futures mises à jour signées." >&2
fi
if [[ -d "$app/.versions" ]]; then
    touch "$app/.versions/revenir-base"
fi
rule=$(mktemp)
trap 'rm -f -- "$rule"' EXIT
printf '%s ALL=(root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/systemctl poweroff\n' "$(id -un)" > "$rule"
sudo visudo -cf "$rule"
sudo install -o root -g root -m 0440 "$rule" /etc/sudoers.d/soundlive-ecrans
cat > "$config_dir/systemd/user/soundlive-audio.service" <<SERVICE
[Unit]
Description=SoundLive - Lecteur audio autonome
After=pipewire.service pipewire-pulse.service wireplumber.service
Wants=pipewire.service pipewire-pulse.service wireplumber.service

[Service]
Type=simple
Environment=SOUNDLIVE_AUDIO_ONLY=1
Environment=SOUNDLIVE_DEVICE_KIND=pi
ExecStart=/usr/bin/python3 "$app/lancer-client.py"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
SERVICE
systemctl --user daemon-reload
systemctl --user enable soundlive-audio.service
systemctl --user enable --now pipewire.socket pipewire-pulse.socket wireplumber.service
echo "Installation terminée. Redémarre le Raspberry Pi pour appliquer les droits audio."
echo "sudo reboot"
