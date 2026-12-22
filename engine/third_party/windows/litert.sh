#!/usr/bin/env bash
# LiteRT 2.1.5 as litert_c.dll, and DPDFNet's model.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

out="$WORK/litert"
rm -rf "$out"; mkdir -p "$out/lib"
cp "$(fetch dpdfnet4)" "$WORK/dpdfnet4.tflite"
for name in litert tensorflow; do
  git init -q "$WORK/src/$name"
  git -C "$WORK/src/$name" config core.longpaths true
  git -C "$WORK/src/$name" fetch -q --depth 1 "$(grep -E "^$name " "$HERE/sources.lock" | cut -d' ' -f3)" \
    "$(grep -E "^$name " "$HERE/sources.lock" | cut -d' ' -f4)"
  git -c advice.detachedHead=false -C "$WORK/src/$name" checkout -q FETCH_HEAD
done
quiet "$out/configure.log" cmake -S "$(native "$HERE/litert")" -B "$(native "$out/cmake")" "${STATIC[@]}" \
  -DLITERT_DIR="$(native "$WORK/src/litert")" -DTENSORFLOW_SOURCE_DIR="$(native "$WORK/src/tensorflow")" \
  -DABSL_MSVC_STATIC_RUNTIME=ON -DCMAKE_CXX_FLAGS="-EHsc -DNOMINMAX"
quiet "$out/build.log" cmake --build "$(native "$out/cmake")" --target litert_c -j "$(jobs)"
archives=()
while IFS= read -r archive; do archives+=("$(native "$archive")"); done < <(find "$out/cmake" -name '*.lib')
dll litert_c "$HERE/litert/exports.txt" "$out" "${archives[@]}"
# as build_litert.sh collects them
OUT="$out"
litert="$WORK/src/litert"
tensorflow="$WORK/src/tensorflow"
eval "$(sed -n '/^for source in "\$litert"/,/^done$/p' "$HERE/build_litert.sh")"
rm -rf "$out/cmake" "$WORK/src/litert" "$WORK/src/tensorflow"
ls -l "$out/lib"
