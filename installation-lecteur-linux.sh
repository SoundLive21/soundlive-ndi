#!/usr/bin/env bash
# Shared by the Raspberry Pi and Ubuntu player installers.

player_directory() {
    local parent=$1
    local current="$parent/soundlive-ndi" legacy="$parent/soundlive-ecrans"
    local staging
    if [[ ! -e $current && -d $legacy ]]; then
        staging=$(mktemp -d "$parent/.soundlive-ndi.XXXXXX") || return
        if ! cp -a -- "$legacy/." "$staging/" || ! mv -T --no-clobber -- "$staging" "$current"; then
            rm -rf -- "$staging"
            echo "Impossible de reprendre le dossier de l’ancien lecteur." >&2
            return 1
        fi
        if [[ -d $staging ]]; then rm -rf -- "$staging"; fi
    fi
    printf '%s\n' "$current"
}

installed_sdl_directory() {
    local parent=$1 autostart=$2 app
    for app in "$parent/soundlive-ndi" "$parent/soundlive-ecrans"; do
        if [[ -r $autostart ]] && grep -Fxq -e "Exec=\"$app/demarrer-ubuntu\"" -e "Exec=$app/demarrer-ubuntu" "$autostart"; then
            printf '%s\n' "$app"
            return
        fi
    done
    if [[ -r $autostart ]] && grep -Eq '^Exec=.*[/]lancer-client\.py(["[:space:]]|$)' "$autostart"; then
        return 1
    fi
    for app in "$parent/soundlive-ndi" "$parent/soundlive-ecrans"; do
        if [[ -x $app/lecteur-ndi-ubuntu && -r $app/lib/libndi.so.6 ]]; then
            printf '%s\n' "$app"
            return
        fi
    done
    return 1
}

install_os_maintenance() (
    local kit=$1 account rule
    account=$(id -un)
    if (( EUID == 0 )) || [[ ! $account =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*$ ]]; then
        echo 'Lance l’activation sous le compte du lecteur, sans sudo.' >&2
        return 1
    fi
    if [[ ! -r "$kit/maintenance-os.sh" || ! -r "$kit/soundlive-ndi-maintenance.service" ]]; then
        echo 'Décompresse le kit SoundLive-NDI complet pour activer la maintenance.' >&2
        return 1
    fi
    rule=$(mktemp) || return
    trap 'rm -f -- "$rule"' EXIT
    printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/soundlive-ndi-maintenance ""\n' "$account" >"$rule"
    sudo visudo -cf "$rule" &&
        sudo install -o root -g root -m 0755 "$kit/maintenance-os.sh" /usr/local/sbin/soundlive-ndi-maintenance &&
        sudo install -o root -g root -m 0644 "$kit/soundlive-ndi-maintenance.service" /etc/systemd/system/soundlive-ndi-maintenance@.service &&
        sudo systemctl daemon-reload &&
        sudo install -o root -g root -m 0440 "$rule" /etc/sudoers.d/soundlive-ndi-maintenance
)

# Configure the dedicated reader to use the control room clock, without DNS.
configure_reader_time() (
    local server=${1:-} ip active
    if [[ -z $server ]]; then
        server=$(/usr/bin/python3 -c 'import json,os,pathlib; p=pathlib.Path(os.environ.get("XDG_CONFIG_HOME",str(pathlib.Path.home()/".config")))/"soundlive-ndi/association.json"; print(json.loads(p.read_text())["server"])') || return 1
    fi
    ip=$(/usr/bin/python3 - "$server" <<'PY'
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import urlsplit
import sys
value=sys.argv[1]
ip=IPv4Address(urlsplit(value if "://" in value else "http://"+value).hostname)
if not any(ip in IPv4Network(net) for net in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
    raise SystemExit("Adresse NTP locale IPv4 requise.")
import socket, struct, os
query = bytes([0x23])+bytes(39)+os.urandom(8)
try:
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((str(ip),123))
        sock.send(query)
        reply=sock.recv(512)
    if len(reply)<48 or reply[0]&7!=4 or reply[0]>>6==3 or not 1<=reply[1]<=15 or reply[24:32]!=query[40:48]:
        raise OSError("Réponse NTP invalide")
except OSError as error:
    raise SystemExit("NTP de la régie indisponible : "+str(error))
print(ip)
PY
    ) || return 1
    if systemctl is-active --quiet chrony.service || systemctl is-active --quiet chronyd.service; then
        if [[ ! -d /etc/chrony/conf.d ]] || ! grep -Eq '^[[:space:]]*confdir[[:space:]]+/etc/chrony/conf.d([[:space:]]|$)' /etc/chrony/chrony.conf; then
            echo "Chrony utilise une configuration personnalisée : ajoute server $ip iburst prefer." >&2
            return 1
        fi
        printf 'server %s iburst prefer\n' "$ip" | sudo tee /etc/chrony/conf.d/90-soundlive-ndi.conf >/dev/null || return 1
        active=chrony.service
        systemctl is-active --quiet "$active" || active=chronyd.service
        sudo systemctl restart "$active" || return 1
        sudo chronyc makestep || true
    elif systemctl cat systemd-timesyncd.service >/dev/null 2>&1; then
        sudo install -d -m 0755 /etc/systemd/timesyncd.conf.d || return 1
        printf '[Time]\nNTP=\nNTP=%s\nFallbackNTP=\n' "$ip" | sudo tee /etc/systemd/timesyncd.conf.d/90-soundlive-ndi.conf >/dev/null || return 1
        sudo systemctl enable --now systemd-timesyncd.service || return 1
        sudo systemctl restart systemd-timesyncd.service || return 1
    else
        echo 'Aucun client NTP compatible installé. Installe systemd-timesyncd ou chrony.' >&2
        return 1
    fi
    printf 'Synchronisation horaire locale configurée : %s (UDP 123).\n' "$ip"
)

prepare_remote_access() {
    local kit=$1 platform=$2
    bash "$kit/installer-ssh-linux.sh" configurer
    if [[ ${SOUNDLIVE_DEPLOY_REMOTE:-0} == 1 ]]; then
        SOUNDLIVE_REMOTE_DESKTOP_NONINTERACTIVE=1 bash "$kit/installer-bureau-distant-linux.sh" "$platform" ||
            echo 'Attention : installation du bureau distant incomplète. Relance installer-bureau-distant-linux.sh sur le lecteur.' >&2
    else
        bash "$kit/installer-bureau-distant-linux.sh" "$platform"
    fi
}

clean_reader_profiles() {
    local previous=$1 ethernet=$2 wifi=$3
    local -a nm=(sudo env LC_ALL=C nmcli)
    local profiles uuid kind name managed failed=0
    local uuid_pattern='^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
    [[ $ethernet =~ $uuid_pattern && ( -z $wifi || $wifi =~ $uuid_pattern ) ]] || return 1
    profiles=$("${nm[@]}" -t -e no -f UUID,TYPE,NAME connection show) || return 1
    while IFS=: read -r uuid kind name; do
        [[ $uuid =~ $uuid_pattern && $uuid != "$ethernet" && $uuid != "$wifi" ]] || continue
        managed=false
        if grep -Fqx -- "$uuid" <<< "$previous"; then
            managed=true
        elif [[ $kind == ethernet || $kind == 802-3-ethernet ]]; then
            if [[ $name == SOUNDLIVE-ETHERNET || $name =~ ^SoundLive\ installation\ [0-9a-f]{8}$ ]]; then
                managed=true
            fi
        elif [[ $kind == wifi || $kind == 802-11-wireless ]]; then
            if [[ $name == SOUNDLIVE-WIFI || $name =~ ^SoundLive\ configuration\ [0-9a-f]{8}$ ]]; then
                managed=true
            fi
        fi
        if $managed; then
            if "${nm[@]}" connection delete uuid "$uuid" >/dev/null; then
                printf 'Ancien profil SoundLive supprimé : %s (%s).\n' "$name" "$uuid"
            else
                printf 'Profil SoundLive à nettoyer manuellement : %s (%s).\n' "$name" "$uuid" >&2
                failed=1
            fi
        fi
    done <<< "$profiles"
    return "$failed"
}

install_pairing_launcher() {
    local kit=$1 app=$2 kind=$3 applications
    install -m 644 "$kit/raccorder-lecteur.py" "$kit/installation_lecteur.py" "$kit/installer-ssh-linux.sh" "$app/"
    printf '%s\n' "$kind" > "$app/type-recepteur"
    applications="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    mkdir -p "$applications"
    local escaped
    escaped=$(printf '%s' "$app" | sed 's/[\\`"$]/\\&/g; s/%/%%/g')
    cat > "$applications/soundlive-ndi-raccordement.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SoundLive-NDI - Raccorder le lecteur
Exec=/usr/bin/python3 "$escaped/raccorder-lecteur.py"
Terminal=true
Categories=AudioVideo;
DESKTOP
}
