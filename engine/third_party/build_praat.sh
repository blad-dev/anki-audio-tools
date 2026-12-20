#!/usr/bin/env bash
# Build Praat 6.1.38 as the static library parselmouth 0.4.7 links, from that release's
# sdist (pinned in sources.lock), so graphs and pitch hums match the original (SPEC D7).
#
# The result goes to engine/third_party/build/<target>/praat/:
#   lib/libpraat.a, lib/libfmt.a   the libraries crates/praat links
#   source -> ../src/praat_parselmouth-0.4.7   headers for the C ABI shim
#
# Praat's own Ogg/Vorbis/Opus copies stay out (praat/CMakeLists.txt, praat/no_ogg.cpp): their
# symbols clash with the FFmpeg build's libvorbis and libopus.
#
# Usage: build_praat.sh [--force]     (TARGET=<name> overrides the folder)
# Needs cmake (and uses ninja when present). Linux and macOS; Windows is a CI canary.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OUT="$WORK/praat"
STAMP="$OUT/.stamp"

stamp_value() { stamp_of "parselmouth" "$HERE/build_praat.sh" "$HERE/praat/CMakeLists.txt" "$HERE/praat/no_ogg.cpp"; }
if [[ "${1:-}" != "--force" && -f "$STAMP" && "$(cat "$STAMP")" == "$(stamp_value)" ]]; then
  echo "third_party: $OUT is up to date"
  exit 0
fi

src="$(unpack "$(fetch parselmouth)")"
# The one source change: Praat's Object Window list (praat.h) holds 10000 entries of ~4 KB that
# its static initializer writes at process start, 42 MB of RSS and ~10k page faults before main.
# Only Praat's GUI and scripts use that list; the engine never does. 100 entries keep its idle RSS
# and start within P9 and P11. Analyses are unchanged (the goldens compare them with parselmouth).
sed -i.orig 's/^#define praat_MAXNUM_OBJECTS 10000 /#define praat_MAXNUM_OBJECTS 100 /' "$src/praat/sys/praat.h"
rm "$src/praat/sys/praat.h.orig"
grep -q '^#define praat_MAXNUM_OBJECTS 100 ' "$src/praat/sys/praat.h" \
  || { echo "build_praat.sh: praat_MAXNUM_OBJECTS not found in praat.h" >&2; exit 1; }
rm -rf "$OUT"
mkdir -p "$OUT/lib"
GENERATOR=(); command -v ninja >/dev/null && GENERATOR=(-G Ninja)
cmake -S "$HERE/praat" -B "$OUT/cmake" "${GENERATOR[@]}" -DPARSELMOUTH_DIR="$src" \
  -DCMAKE_BUILD_TYPE=Release >"$OUT/configure.log"
cmake --build "$OUT/cmake" --target praat fmt -j "$(jobs)" >"$OUT/build.log" 2>&1 \
  || { tail -n 40 "$OUT/build.log" >&2; exit 1; }
find "$OUT/cmake" \( -name 'libpraat.a' -o -name 'libfmt.a' -o -name 'praat.lib' -o -name 'fmt.lib' \) \
  -exec cp {} "$OUT/lib/" \;
ln -s "../src/$(basename "$src")" "$OUT/source"
stamp_value >"$STAMP"
echo "third_party: built $OUT"
