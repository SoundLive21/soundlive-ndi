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
echo "=== Bibliothèques ==="
unzip -Z1 "$apk" | grep '^lib/.*\.so$' || true
echo "=== Signature Android 11 ==="
"$tools/apksigner" verify --min-sdk-version 30 --max-sdk-version 30 --verbose "$apk"
