#!/usr/bin/env bash
# Build LiteRT 2.1.5's interpreter (TensorFlow Lite) as the static library DPDFNet runs on, and fetch DPDFNet's model.
#
# The result goes to engine/third_party/build/<target>/:
#   litert/lib/liblitert_c.a   one object; only the C API functions of litert/exports.txt are visible, because its
#                              Abseil, FlatBuffers and cpuinfo would clash with other libraries' copies
#   dpdfnet4.tflite            the original's model file (SPEC D6)
#
# LiteRT and TensorFlow (for its headers) are pinned by commit in sources.lock; LiteRT's CMake files pin the rest by
# commit. Only the results stay: sources and objects take 2.5 GB.
#
# Usage: build_litert.sh [--force]     (TARGET=<name> overrides the folder)
# Needs cmake and git (and uses ninja when present). Linux and macOS.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OUT="$WORK/litert"
STAMP="$OUT/.stamp"

stamp_value() {
  stamp_of "litert tensorflow dpdfnet4" "$HERE/build_litert.sh" "$HERE/litert/CMakeLists.txt" "$HERE/litert/exports.txt"
}
if [[ "${1:-}" != "--force" && -f "$STAMP" && "$(cat "$STAMP")" == "$(stamp_value)" ]]; then
  echo "third_party: $OUT is up to date"
  exit 0
fi

clone() { # name in sources.lock -> its working tree at the pinned commit
  local name="$1" url commit dir="$WORK/src/$1"
  url="$(grep -E "^$name " "$HERE/sources.lock" | cut -d' ' -f3)"
  commit="$(grep -E "^$name " "$HERE/sources.lock" | cut -d' ' -f4)"
  if [[ "$(git -C "$dir" rev-parse HEAD 2>/dev/null)" != "$commit" ]]; then
    rm -rf "$dir"
    git init -q "$dir"
    git -C "$dir" fetch -q --depth 1 "$url" "$commit"
    git -c advice.detachedHead=false -C "$dir" checkout -q FETCH_HEAD
  fi
  echo "$dir"
}

cp "$(fetch dpdfnet4)" "$WORK/dpdfnet4.tflite"
litert="$(clone litert)"
tensorflow="$(clone tensorflow)"
mkdir -p "$OUT/lib"
GENERATOR=(); command -v ninja >/dev/null && GENERATOR=(-G Ninja)
# The policy version: CMake 4 refuses the old files of LiteRT's dependencies without it.
cmake -S "$HERE/litert" -B "$OUT/cmake" ${GENERATOR[@]+"${GENERATOR[@]}"} -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DLITERT_DIR="$litert" -DTENSORFLOW_SOURCE_DIR="$tensorflow" \
  >"$OUT/configure.log" 2>&1 || { tail -n 40 "$OUT/configure.log" >&2; exit 1; }
cmake --build "$OUT/cmake" --target litert_c -j "$(jobs)" >"$OUT/build.log" 2>&1 \
  || { tail -n 40 "$OUT/build.log" >&2; exit 1; }

# One object with what the exported functions need, everything else made private.
archives=()
while IFS= read -r archive; do archives+=("$archive"); done < <(find "$OUT/cmake" -name '*.a')
object="$OUT/lib/litert_c.o"
rm -f "$object" "$OUT/lib/liblitert_c.a"
if [[ "$(uname -s)" == Darwin ]]; then
  needed=(); while read -r name; do needed+=(-u "_$name"); done <"$HERE/litert/exports.txt"
  sed 's/^/_/' "$HERE/litert/exports.txt" >"$OUT/exports.txt"
  ld -r -arch "$(uname -m)" "${needed[@]}" -exported_symbols_list "$OUT/exports.txt" "${archives[@]}" -o "$object"
else
  needed=(); while read -r name; do needed+=(-u "$name"); done <"$HERE/litert/exports.txt"
  ld -r --force-group-allocation "${needed[@]}" --start-group "${archives[@]}" --end-group -o "$object"
  objcopy --keep-global-symbols="$HERE/litert/exports.txt" "$object"
fi
ar rcs "$OUT/lib/liblitert_c.a" "$object"
# The license texts of all it is made of, for the engine pack (SPEC §7).
rm -rf "$OUT/licenses"
for source in "$litert" "$tensorflow" "$OUT"/cmake/*/; do
  name="$(basename "$source" -source)"
  find "$source" -maxdepth 1 -type f \( -iname 'LICENSE*' -o -iname 'COPYING*' -o -iname 'NOTICE*' -o -path '*/fft2d/readme*' \) \
    | while IFS= read -r text; do mkdir -p "$OUT/licenses/$name"; cp "$text" "$OUT/licenses/$name/"; done
done
rm -rf "$object" "$OUT/cmake" "$WORK/src/litert" "$WORK/src/tensorflow"
stamp_value >"$STAMP"
echo "third_party: built $OUT"
