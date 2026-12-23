#!/usr/bin/env bash
# The source archives of the linked libraries whose licenses ask for them (LGPL, GPL), in one file for the engine's
# release page: their own pages may be gone one day. Usage: pack_sources.sh <file.tar>
set -euo pipefail
. "$(dirname "$0")/common.sh"

made="$(mktemp -d)"
trap 'rm -rf "$made"' EXIT
for name in ffmpeg lame libogg libvorbis libopus parselmouth rnnoise; do
  cp "$(fetch "$name")" "$made/"
done
cp "$HERE/sources.lock" "$made/"
mkdir -p "$(dirname "$1")"
tar -cf "$1" -C "$made" .
