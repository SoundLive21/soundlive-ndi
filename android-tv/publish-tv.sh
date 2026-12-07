#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
version=$(sed -n "s/.*versionName '\\([^']*\\)'.*/\\1/p" app/build.gradle)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
tag="tv-v$version"
repo="SoundLive21/soundlive-ndi"
for abi in armeabi-v7a arm64-v8a; do
  bash build-tv.sh "$abi"
done
# This publishes the two locally signed APKs; no signing key is uploaded.
gh release create "$tag" dist/SoundLive-TV-armeabi-v7a.apk dist/SoundLive-TV-arm64-v8a.apk \
  --repo "$repo" --target "$(git rev-parse HEAD)" --title "SoundLive TV $version" --latest=false --prerelease=false
# A TV release must be stable, but must never become the latest regie release.
gh release edit "$tag" --repo "$repo" --prerelease=false --latest=false
gh release view "$tag" --repo "$repo" --json isDraft,isPrerelease --jq '(.isDraft == false and .isPrerelease == false)' | grep -qx true

