#!/usr/bin/env bash
# Writes goldens/deep_filter_*.wav, and the e2e sample's 3d8ca69aee6_deep_filter_pf.wav: what the original's `deep-filter` program makes of a real recording.
# The program is built here from its release's tag, unmodified. Usage, from the repository root:
#   engine/crates/neural/tests/make_deep_filter_goldens.sh <an empty folder to build in>
set -euo pipefail
work="$(cd "$1" && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
ffmpeg="$(ls "$root"/engine/third_party/build/*/prefix/bin/ffmpeg | head -n 1)"
git -c advice.detachedHead=false clone -q --depth 1 --branch v0.5.6 https://github.com/Rikorose/DeepFilterNet "$work/src"
# The tag's lock file, except for `time`: 0.3.28 does not compile with Rust 1.80 and later.
(cd "$work/src" && cargo update -q -p time --precise 0.3.36 &&
  cargo build -q --release -p deep_filter --bin deep-filter --no-default-features \
    --features bin,tract,wav-utils,transforms,default-model)
"$ffmpeg" -nostdin -loglevel error -y -i "$root/tests/e2e/fixtures/audio/forvo_Vertrag.ogg" \
  -ac 1 -ar 48000 -c:a pcm_s16le "$work/in.wav"
"$work/src/target/release/deep-filter" -D -o "$work/plain" "$work/in.wav"
"$work/src/target/release/deep-filter" -D --pf -o "$work/pf" "$work/in.wav"
cp "$work/in.wav" "$here/goldens/deep_filter_in.wav"
cp "$work/plain/in.wav" "$here/goldens/deep_filter_plain.wav"
cp "$work/pf/in.wav" "$here/goldens/deep_filter_pf.wav"
audio="$root/tests/e2e/fixtures/audio"
"$ffmpeg" -nostdin -loglevel error -y -i "$audio/3d8ca69aee6_input_48k_mono.wav" -ac 1 -ar 48000 -c:a pcm_s16le \
  "$work/sample.wav"
"$work/src/target/release/deep-filter" -D --pf -o "$work/pf" "$work/sample.wav"
cp "$work/pf/sample.wav" "$audio/3d8ca69aee6_deep_filter_pf.wav"
