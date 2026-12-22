#!/usr/bin/env bash
# sherpa-onnx 1.13.2 with onnxruntime 1.24.4 as sherpa_c.dll, from the static libraries of its release, and the models.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

out="$WORK/sherpa"
archives=()
rm -rf "$out"; mkdir -p "$out/lib" "$out/src" "$out/include" "$out/spleeter"
tar -xf "$(fetch sherpa-x86_64-windows)" -C "$out/src"
cp "$(fetch silero)" "$WORK/silero_vad.onnx"
tar -xf "$(fetch spleeter)" -C "$out/spleeter"
for stem in vocals accompaniment; do
  find "$out/spleeter" -name "$stem.fp16.onnx" -exec cp {} "$WORK/spleeter_$stem.onnx" \;
done
grep -v '#include "onnxruntime_ep_c_api.h"' "$(fetch onnxruntime-header)" >"$out/include/onnxruntime_c_api.h"
find "$out/src" -name '*.lib' -exec ls -l {} +
while IFS= read -r archive; do archives+=("$(native "$archive")"); done < <(find "$out/src" -name '*.lib')
dll sherpa_c "$HERE/sherpa/exports.txt" "$out" "${archives[@]}"
rm -rf "$out/src" "$out/spleeter"
ls -l "$out/lib"
