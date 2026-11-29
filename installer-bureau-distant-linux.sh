#!/usr/bin/env bash
# Configure sharing of the active desktop used by SoundLive-NDI.
set -euo pipefail

if (( EUID == 0 )); then
    echo 'Lance ce script sous le compte de la session graphique, sans sudo.' >&2
    exit 1
fi
mode=${1:-auto}
if [[ $mode == auto ]]; then
    if [[ -r /proc/device-tree/model ]] && [[ $(tr -d '\0' < /proc/device-tree/model) == *"Raspberry Pi"* ]]; then
        mode=pi
    else
        mode=ubuntu
    fi
fi
if [[ $mode != pi && $mode != ubuntu ]]; then
    echo "Usage : bash installer-bureau-distant-linux.sh [pi|ubuntu]" >&2
    exit 2
fi
noninteractive=${SOUNDLIVE_REMOTE_DESKTOP_NONINTERACTIVE:-0}
if [[ $noninteractive == 1 ]]; then sudo -n -v; else sudo -v; fi
install_package() {
    if ! dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -Fxq 'install ok installed'; then
        sudo apt-get update
        sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y "$1"
    fi
}

install_package tigervnc-viewer
session=${XDG_SESSION_TYPE:-}
desktop=${XDG_CURRENT_DESKTOP:-}
desktop=${desktop,,}
if [[ $session != x11 && $session != wayland ]]; then
    while read -r id _; do
        [[ $(loginctl show-session "$id" -p Name --value 2>/dev/null) == "$(id -un)" ]] || continue
        type=$(loginctl show-session "$id" -p Type --value 2>/dev/null || true)
        if [[ $type == x11 || $type == wayland ]]; then
            session=$type
            if [[ -z $desktop ]]; then
                desktop=$(loginctl show-session "$id" -p Desktop --value 2>/dev/null || true)
                desktop=${desktop,,}
            fi
            break
        fi
    done < <(loginctl list-sessions --no-legend 2>/dev/null)
fi
# A remote installation may precede the first graphical login.
if [[ $mode == ubuntu && $session != x11 && ( -z $desktop || $session != wayland ) ]]; then
    if [[ -d /usr/share/gnome-shell ]] || dpkg-query -W -f='${Status}' gnome-shell 2>/dev/null | grep -Fxq 'install ok installed'; then
        desktop=gnome
        [[ $session == wayland ]] || session=wayland
    elif [[ -d /usr/share/xsessions && ! -d /usr/share/wayland-sessions ]]; then
        session=x11
    fi
fi
if [[ $mode == pi && $session != x11 ]] && command -v raspi-config >/dev/null; then
    install_package wayvnc
    sudo raspi-config nonint do_vnc 0
    echo 'VNC activé sur Raspberry Pi OS. Utilise les identifiants du Pi avec un client compatible WayVNC.'
elif [[ $mode == ubuntu && $session == wayland && ( $desktop == *gnome* || $desktop == *ubuntu* ) ]]; then
    install_package gnome-remote-desktop
    install_package gnome-keyring
    rm -f -- "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/soundlive-vnc.desktop"
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
    keydir="${XDG_DATA_HOME:-$HOME/.local/share}/keyrings"
    collection=/org/freedesktop/secrets/collection/soundlive
    secret_call() {
        busctl --user --timeout=5s call org.freedesktop.secrets /org/freedesktop/secrets org.freedesktop.Secret.Service "$@"
    }
    secret_property() {
        busctl --user --timeout=5s get-property org.freedesktop.secrets "$collection" org.freedesktop.Secret.Collection "$1"
    }
    echo 'GNOME Wayland : trousseau dédié RDP sans chiffrement au repos.'
    if [[ $(id -un) != soundlive ]]; then
        if [[ $noninteractive == 1 || ! -t 0 ]]; then
            echo 'Compte non dédié : relance ce script en mode interactif pour configurer RDP.'
            exit 0
        fi
        read -r -p 'Utiliser un trousseau non chiffré sur ce compte dédié ? [o/N] ' consent
        [[ $consent == o || $consent == O ]] || exit 0
    fi
    install -d -m 700 "$keydir"
    if [[ ! -e $keydir/soundlive.keyring ]]; then
        (umask 077; set -o noclobber; cat > "$keydir/soundlive.keyring" <<'KEYRING'
[keyring]
display-name=soundlive
ctime=0
mtime=0
lock-on-idle=false
lock-after=false
KEYRING
        )
    fi
    if ! grep -Iq '^\[keyring\]$' "$keydir/soundlive.keyring"; then
        echo 'Trousseau soundlive existant non textuel : conservé. Configuration manuelle requise.' >&2
        exit 1
    fi
    chmod 600 "$keydir/soundlive.keyring"
    if [[ -f $keydir/default && ! -e $keydir/default.before-soundlive ]]; then
        (umask 077; cp -- "$keydir/default" "$keydir/default.before-soundlive")
    fi
    if [[ -S $XDG_RUNTIME_DIR/bus ]] && secret_property Locked >/dev/null 2>&1; then
        secret_call SetAlias so default "$collection" >/dev/null
        secret_call Unlock ao 1 "$collection" >/dev/null
        if [[ $(secret_property Locked) != 'b false' ]]; then
            echo 'Déverrouille le trousseau soundlive dans Seahorse puis relance ce script.' >&2
            exit 1
        fi
    else
        alias_tmp=$(mktemp "$keydir/.soundlive-default.XXXXXX")
        printf '%s' soundlive > "$alias_tmp"
        chmod 600 "$alias_tmp"
        mv -f -- "$alias_tmp" "$keydir/default"
        echo 'Trousseau préparé. Après redémarrage de la session GNOME, relance ce script pour définir les identifiants RDP.'
        exit 0
    fi
    status=$(LC_ALL=C grdctl status 2>/dev/null || true)
    if [[ $(secret_property Items) == 'ao 0' || $status != *'Username: (hidden)'* || $status != *'Password: (hidden)'* ]]; then
        if [[ $noninteractive == 1 || ! -t 0 ]]; then
            echo 'Trousseau configuré. Relance ce script en SSH interactif pour définir le mot de passe RDP.'
            exit 0
        fi
        read -r -s -p 'Mot de passe RDP (distinct du mot de passe Ubuntu) : ' rdp_password
        echo
        [[ -n $rdp_password ]] || { echo 'Mot de passe vide refusé.' >&2; exit 1; }
        grdctl rdp set-credentials "$(id -un)" "$rdp_password"
        unset rdp_password
    fi
    tlsdir="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-remote-desktop"
    install -d -m 700 "$tlsdir"
    if ! grep -Eq 'TLS certificate:[[:space:]]+/' <<< "$status" || ! grep -Eq 'TLS key:[[:space:]]+/' <<< "$status"; then
        install_package openssl
        if [[ ! -s $tlsdir/rdp-tls.key && ! -s $tlsdir/rdp-tls.crt ]]; then
            (umask 077; openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=$(hostname)" -keyout "$tlsdir/rdp-tls.key" -out "$tlsdir/rdp-tls.crt")
        fi
        [[ -s $tlsdir/rdp-tls.key && -s $tlsdir/rdp-tls.crt ]] || exit 1
        chmod 600 "$tlsdir/rdp-tls.key"
        grdctl rdp set-tls-key "$tlsdir/rdp-tls.key"
        grdctl rdp set-tls-cert "$tlsdir/rdp-tls.crt"
    fi
    grdctl rdp disable-view-only
    grdctl rdp enable
    systemctl --user enable --now gnome-remote-desktop.service
    systemctl --user restart gnome-remote-desktop.service
    grdctl status
    echo 'Partage RDP configuré. Vérifie la connexion après redémarrage.'
elif [[ $session == x11 ]]; then
    install_package tigervnc-scraping-server
    install_package tigervnc-tools
    passfile="$HOME/.vnc/passwd"
    install -d -m 700 "$HOME/.vnc"
    if [[ ! -s $passfile ]]; then
        if [[ $noninteractive == 1 ]]; then
            echo 'TigerVNC Server installé. Pour activer le partage sécurisé, relance ce script localement ou dans un terminal SSH interactif et choisis le mot de passe VNC.'
            exit 0
        fi
        echo 'Choisis le mot de passe VNC pour cette session.'
        tigervncpasswd "$passfile"
    fi
    if [[ ! -s $passfile ]]; then
        echo 'Le mot de passe VNC est nécessaire.' >&2
        exit 1
    fi
    chmod 600 "$passfile"
    autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
    bindir="$HOME/.local/bin"
    install -d -m 700 "$bindir"
    launcher="$bindir/soundlive-vnc-x11"
    cat > "$launcher" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail
exec /usr/bin/x0tigervncserver -fg -localhost no -SecurityTypes TLSVnc \
    -PasswordFile "$HOME/.vnc/passwd" -rfbport 5900
LAUNCHER
    chmod 700 "$launcher"
    install -d "$autostart"
    cat > "$autostart/soundlive-vnc.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SoundLive VNC
Exec=$launcher
Terminal=false
DESKTOP
    if [[ -n ${DISPLAY:-} ]]; then
        if [[ -n $(ss -H -ltn '( sport = :5900 )' 2>/dev/null || true) ]]; then
            echo 'Le port TCP 5900 est déjà occupé : vérifie le serveur VNC existant.'
        else
            mkdir -p "${XDG_STATE_HOME:-$HOME/.local/state}/soundlive-ndi"
            logfile="${XDG_STATE_HOME:-$HOME/.local/state}/soundlive-ndi/vnc.log"
            nohup "$launcher" > "$logfile" 2>&1 </dev/null &
            sleep 2
            if [[ -n $(ss -H -ltn '( sport = :5900 )' 2>/dev/null || true) ]]; then
                echo 'TigerVNC actif sur TCP 5900 pour la session X11 courante.'
            else
                echo "TigerVNC n'écoute pas encore sur TCP 5900. Diagnostic : $logfile" >&2
            fi
        fi
    else
        echo 'Pas de DISPLAY X11 actif : TigerVNC sera lancé à la prochaine ouverture de session graphique.'
    fi
elif [[ $session == wayland ]] && viewer=$(command -v w0vncserver || command -v w0tigervncserver); then
    install_package tigervnc-tools
    passfile="$HOME/.config/tigervnc/passwd"
    install -d -m 700 "$(dirname -- "$passfile")"
    if [[ ! -s $passfile ]]; then
        if [[ $noninteractive == 1 ]]; then
            echo 'Serveur VNC installé ; mot de passe à définir en session interactive.'
            exit 0
        fi
        tigervncpasswd "$passfile"
    fi
    chmod 600 "$passfile"
    autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
    install -d "$autostart"
    cat > "$autostart/soundlive-vnc.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SoundLive VNC
Exec=$viewer -PasswordFile=$passfile -rfbport=5900
Terminal=false
DESKTOP
    echo 'Serveur VNC Wayland configuré. Rouvre ta session et vérifie TCP 5900.'
elif [[ $mode == ubuntu && $noninteractive == 1 ]]; then
    # Install both supported implementations when no graphical session can be identified.
    install_package gnome-remote-desktop
    install_package tigervnc-scraping-server
    install_package tigervnc-tools
    echo 'Serveurs RDP et VNC installés. La session graphique doit être identifiée et le partage configuré avec des identifiants.'
else
    echo "Aucun serveur VNC compatible n'a été configuré pour la session ${session:-inconnue}." >&2
    echo 'Sur Ubuntu GNOME/Wayland, utilise le partage RDP intégré de GNOME.' >&2
fi
