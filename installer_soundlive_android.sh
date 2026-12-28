#!/usr/bin/env bash
set -Eeuo pipefail

# Camera Android : compilation depuis la branche ESP32 et installation ADB.
# Usage : bash installer_soundlive_android.sh [--build-only | IP[:port] | serie USB ...]
REPO="${SOUNDLIVE_REPO:-$HOME/vscode/soundlive-ndi}"
BRANCH="${SOUNDLIVE_BRANCH:-feature/esp32-firmware}"
WORK="${SOUNDLIVE_WORKTREE:-$HOME/vscode/soundlive-esp32-android}"
PROJECT="android"
ACTIVITY="fr.soundlive.camera/.MainActivity"
DEFAULT_DEVICE="${SOUNDLIVE_DEFAULT_DEVICE:-10.10.2.75}"
REF="refs/remotes/origin/$BRANCH"
ESP32_CORE="3.3.12"
ESP32_INDEX="https://espressif.github.io/arduino-esp32/package_esp32_index.json"

die() { printf 'ERREUR : %s\n' "$*" >&2; exit 1; }
BUILD_ONLY=0
if [[ "${1:-}" == --build-only ]]; then
    BUILD_ONLY=1
    shift
    [[ $# -eq 0 ]] || die "Ne pas fournir de cibles avec --build-only."
fi
for cmd in git java realpath python3 arduino-cli; do
    command -v "$cmd" >/dev/null || die "$cmd est introuvable."
done
if [[ "$BUILD_ONLY" == 0 ]]; then command -v adb >/dev/null || die "adb est introuvable."; fi

# Ne pas changer la branche principale du depot de travail existant.
git -C "$REPO" rev-parse --git-dir >/dev/null || die "Depot introuvable : $REPO"
git check-ref-format --branch "$BRANCH" >/dev/null || die "Branche Git invalide : $BRANCH"
printf '\n=== Branche : %s ===\n' "$BRANCH"
git -C "$REPO" fetch origin "refs/heads/$BRANCH:$REF"
if [[ ! -e "$WORK" ]]; then
    git -C "$REPO" worktree add --detach "$WORK" "$REF"
else
    [[ "$(git -C "$WORK" rev-parse --show-toplevel)" == "$(realpath "$WORK")" ]] || die "Dossier de compilation non valide."
    [[ "$(git -C "$WORK" rev-parse --path-format=absolute --git-common-dir)" == "$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)" ]] || die "Dossier rattache a un autre depot."
    git -C "$WORK" diff --quiet && git -C "$WORK" diff --cached --quiet || die "Modifications locales dans $WORK : rien n'a ete ecrase."
    git -C "$WORK" switch --detach "$REF"
fi
git -C "$WORK" log -1 --oneline
DIR="$WORK/mobile-camera/$PROJECT"
ORIGINAL="$REPO/mobile-camera/$PROJECT"

# Reutiliser la configuration Android SDK du depot existant si disponible.
if [[ ! -e "$DIR/local.properties" ]]; then
    for src in "$ORIGINAL/local.properties" "$REPO/mobile-camera/android/local.properties" "$REPO/mobile-camera/ptz-controller/local.properties"; do
        if [[ -f "$src" ]]; then cp "$src" "$DIR/local.properties"; break; fi
    done
fi

valid_sdk() { [[ -n "$1" && -f "$1/include/Processing.NDI.Lib.h" && -f "$1/lib/arm64-v8a/libndi.so" ]]; }
SDK="${NDI_SDK_DIR:-}"
if ! valid_sdk "$SDK"; then
    for candidate in "$ORIGINAL/sdk" "$REPO/mobile-camera/sdk" "$REPO/mobile-camera/android/sdk" "$REPO/mobile-camera/ptz-controller/sdk" "$HOME/NDI SDK for Android"; do
        if valid_sdk "$candidate"; then SDK="$candidate"; break; fi
    done
fi
if ! valid_sdk "$SDK"; then
    printf 'Le SDK NDI doit contenir include/Processing.NDI.Lib.h et lib/arm64-v8a/libndi.so.\n'
    read -r -p "Chemin du SDK NDI Android : " SDK
fi
valid_sdk "$SDK" || die "SDK NDI Android incomplet : $SDK"
export NDI_SDK_DIR="$(realpath "$SDK")"

# Arduino CLI est indispensable : Gradle compile le firmware depuis esp32/.
# Installer le core exact seulement si celui-ci n'est pas encore disponible.
printf '\n=== Verification du core ESP32 %s ===\n' "$ESP32_CORE"
if ! arduino-cli core list | awk -v version="$ESP32_CORE" '$1=="esp32:esp32" && $2==version {found=1} END {exit !found}'; then
    arduino-cli core update-index --additional-urls "$ESP32_INDEX"
    arduino-cli core install "esp32:esp32@$ESP32_CORE" --additional-urls "$ESP32_INDEX"
fi

# Le firmware est maintenant integre automatiquement par la tache Gradle
# bundleDockFirmware. Aucun clone de l'ancien depot prive n'est necessaire.
printf '\n=== Compilation Camera Android + firmware ESP32 ===\n'
WRAPPER=""
for candidate in "$DIR/gradlew" "$ORIGINAL/gradlew" "$REPO/mobile-camera/android/gradlew" "$REPO/mobile-camera/ptz-controller/gradlew"; do
    if [[ -f "$candidate" ]]; then WRAPPER="$candidate"; break; fi
done
if [[ -n "$WRAPPER" ]]; then
    bash "$WRAPPER" -p "$DIR" :app:assembleDebug
elif command -v gradle >/dev/null; then
    gradle -p "$DIR" :app:assembleDebug
else
    die "Gradle 8.9 ou le wrapper Gradle existant est necessaire."
fi

APK="$DIR/app/build/outputs/apk/debug/app-debug.apk"
[[ -s "$APK" ]] || die "APK introuvable : $APK"
# Ne jamais installer un APK qui n'embarque pas un firmware valide.
python3 - "$APK" <<'PY_FIRMWARE'
import hashlib
import re
import sys
import zipfile
try:
    with zipfile.ZipFile(sys.argv[1]) as apk:
        meta = apk.read("assets/dock-firmware.txt").decode("utf-8").splitlines()
        image = apk.read("assets/dock_s21fe.ino.bin")
    if len(meta) < 3 or not re.fullmatch(r"[1-9][0-9]*", meta[0]):
        raise ValueError("version FIRM absente ou invalide")
    if len(image) < 1024 or image[0] != 0xE9:
        raise ValueError("image ESP32 invalide")
    if not re.fullmatch(r"[a-fA-F0-9]{32}", meta[1]) or hashlib.md5(image).hexdigest() != meta[1].lower():
        raise ValueError("MD5 du firmware incorrect")
    if not re.fullmatch(r"[a-fA-F0-9]{40}", meta[2]):
        raise ValueError("revision source firmware invalide")
    print(f"Firmware ESP32 V{meta[0]} integre : {len(image)} octets, MD5 OK")
    if len(meta) > 3 and meta[3] == "PRODUCTION_UNCALIBRATED":
        print("Mode reel : armement bloque avant calibration des moteurs.")
except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
    sys.exit(f"ERREUR : APK sans firmware ESP32 valide : {exc}")
PY_FIRMWARE
printf '\nAPK : %s\n' "$APK"
[[ "$BUILD_ONLY" == 0 ]] || exit 0

adb start-server
adb devices -l
if [[ $# -gt 0 ]]; then
    devices=("$@")
else
    printf 'Saisis une IP, une IP:port, un numero de serie USB ou plusieurs cibles separees par des espaces.\n'
    read -r -p "Camera(s) Android [$DEFAULT_DEVICE] (non = compilation seule) : " list
    list="${list:-$DEFAULT_DEVICE}"
    [[ "$list" != non ]] || exit 0
    read -r -a devices <<< "$list"
fi
[[ ${#devices[@]} -gt 0 ]] || die "Aucune cible ADB."
for dev in "${devices[@]}"; do
    if [[ "$dev" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then dev="$dev:5555"; fi
    if [[ "$dev" == *:* ]]; then adb connect "$dev" || true; fi
    if [[ "$(adb -s "$dev" get-state 2>/dev/null || true)" != device ]]; then
        adb devices -l
        die "$dev non connecte ou non autorise. Verifie le port ADB et accepte le debogage USB/Wi-Fi sur l'appareil."
    fi
    printf '\n=== Installation sur %s ===\n' "$dev"
    # Mise a jour en conservant les donnees et les reglages.
    adb -s "$dev" install -r "$APK"
    adb -s "$dev" shell am start -W -n "$ACTIVITY"
done
printf '\nInstallation Camera Android terminee.\n'
