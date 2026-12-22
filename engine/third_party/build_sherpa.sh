#!/usr/bin/env bash
# Make the static library Silero VAD and Spleeter run on from sherpa-onnx 1.13.2's release (with onnxruntime 1.24.4), and
# fetch the models.
#
# The result goes to engine/third_party/build/<target>/:
#   sherpa/lib/libsherpa_c.a   one object; only the C API functions of sherpa/exports.txt are visible, and only what
#                              they need is left
#   sherpa/include/            onnxruntime's C header
#   silero_vad.onnx, spleeter_{vocals,accompaniment}.onnx   the original's model files (SPEC D6)
#
# Usage: build_sherpa.sh [--force]     (TARGET=<name> overrides the folder)
# Linux and macOS.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OUT="$WORK/sherpa"
STAMP="$OUT/.stamp"
ARCHIVE="sherpa-$MACHINE-$(uname -s | tr '[:upper:]' '[:lower:]')"

stamp_value() { stamp_of "$ARCHIVE silero spleeter onnxruntime-header" "$HERE/build_sherpa.sh" "$HERE/sherpa/exports.txt"; }
if [[ "${1:-}" != "--force" && -f "$STAMP" && "$(cat "$STAMP")" == "$(stamp_value)" ]]; then
  echo "third_party: $OUT is up to date"
  exit 0
fi

archive="$(fetch "$ARCHIVE")"
model="$(fetch silero)"
spleeter="$(fetch spleeter)"
header="$(fetch onnxruntime-header)"
rm -rf "$OUT"
mkdir -p "$OUT/lib" "$OUT/src" "$OUT/include"
tar -xf "$archive" -C "$OUT/src"
cp "$model" "$WORK/silero_vad.onnx"
mkdir "$OUT/spleeter"
tar -xf "$spleeter" -C "$OUT/spleeter"
for stem in vocals accompaniment; do
  find "$OUT/spleeter" -name "$stem.fp16.onnx" -exec cp {} "$WORK/spleeter_$stem.onnx" \;
done
rm -rf "$OUT/spleeter"
# its last line includes a header for writing execution providers
grep -v '#include "onnxruntime_ep_c_api.h"' "$header" >"$OUT/include/onnxruntime_c_api.h"

archives=()
while IFS= read -r library; do archives+=("$library"); done < <(find "$OUT/src" -name '*.a')
object="$OUT/lib/sherpa_c.o"
if [[ "$(uname -s)" == Darwin ]]; then
  needed=(); while read -r name; do needed+=(-u "_$name"); done <"$HERE/sherpa/exports.txt"
  sed 's/^/_/' "$HERE/sherpa/exports.txt" >"$OUT/exports.txt"
  ld -r -arch "$(uname -m)" "${needed[@]}" -exported_symbols_list "$OUT/exports.txt" "${archives[@]}" -o "$object"
else
  needed=(); while read -r name; do needed+=(-u "$name"); done <"$HERE/sherpa/exports.txt"
  ld -r --gc-sections --force-group-allocation "${needed[@]}" --start-group "${archives[@]}" --end-group -o "$object"
  # GNU's unique symbols (static variables of inline functions) stay global whatever objcopy is told, and Eigen's are in
  # LiteRT too, so they get names of their own. None belongs to the C++ runtime.
  nm "$object" | awk '$2 == "u" { print $3, "sherpa." $3 }' >"$OUT/unique.txt"
  objcopy --strip-debug --keep-global-symbols="$HERE/sherpa/exports.txt" --redefine-syms="$OUT/unique.txt" "$object"
fi
ar rcs "$OUT/lib/libsherpa_c.a" "$object"
rm -rf "$object" "$OUT/src"
stamp_value >"$STAMP"
echo "third_party: built $OUT"
