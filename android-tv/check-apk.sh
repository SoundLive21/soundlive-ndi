#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
apk="${1:-app/build/outputs/apk/debug/app-debug.apk}"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
tools="$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
[[ -f "$apk" ]] || { echo "APK introuvable : $apk"; exit 1; }
[[ -x "$tools/aapt" && -x "$tools/apksigner" ]] || { echo "Android SDK Build Tools introuvables dans $sdk"; exit 1; }
echo "=== Taille et SHA-256 ==="
ls -lh "$apk"
sha256sum "$apk"
echo "=== Intégrité ZIP ==="
unzip -tq "$apk"
echo "=== Manifeste ==="
"$tools/aapt" dump badging "$apk" | grep -E "^(package:|sdkVersion:|targetSdkVersion:|native-code:|application-label:|application-debuggable)"
echo "=== Icônes Android TV ==="
# The install-test APK has its own identity and intentionally has no TV branding.
badging="$("$tools/aapt" dump badging "$apk")"
if grep -q "^package: name='fr.soundlive.tv' " <<<"$badging"; then
    resources="$("$tools/aapt" dump resources "$apk")"
    for resource in mipmap/soundlive_tv_icon mipmap/soundlive_tv_banner; do
        grep -Fq ":$resource" <<<"$resources" || { echo "Ressource TV absente : $resource"; exit 1; }
    done
    manifest="$("$tools/aapt" dump xmltree "$apk" AndroidManifest.xml)"
    grep -Fq 'android.intent.category.LEANBACK_LAUNCHER' <<<"$manifest" || { echo "Entrée du lanceur Android TV absente"; exit 1; }
    grep -Fq 'android.intent.category.LAUNCHER' <<<"$manifest" || { echo "Entrée du lanceur classique absente"; exit 1; }
    grep -Fq 'SoundLiveTvLauncher' <<<"$manifest" || { echo "Composant TV dédié absent"; exit 1; }
    echo "Icône PNG et bannière SoundLive présentes ; composant TV dédié." 
    echo "$badging" | grep -E '^(application-icon-|application:|launchable-activity:|leanback-launchable-activity:)' || true
fi
echo "=== Bibliothèques ==="
unzip -Z1 "$apk" | grep '^lib/.*\.so$' || true
echo "=== Signature Android 11 ==="
"$tools/apksigner" verify --min-sdk-version 30 --max-sdk-version 30 --verbose "$apk"
