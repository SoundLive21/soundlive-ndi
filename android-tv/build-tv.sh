#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
abi="${1:-armeabi-v7a}"
gradle --no-daemon clean :app:assembleDebug "-PtvAbi=$abi"
apk="app/build/outputs/apk/debug/app-debug.apk"
bash check-apk.sh "$apk"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
tools="$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
badging="$("$tools/aapt" dump badging "$apk")"
grep -q "^package: name='fr.soundlive.tv' " <<<"$badging" || { echo "Erreur : ce paquet n'est pas SoundLive TV"; exit 1; }
grep -q "^application-label:'SoundLive TV'$" <<<"$badging" || { echo "Erreur : nom de l'application incorrect"; exit 1; }
mkdir -p dist
out="dist/SoundLive-TV-${abi}.apk"
cp "$apk" "$out"
echo "APK vérifié : $(realpath "$out")"
