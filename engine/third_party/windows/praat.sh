#!/usr/bin/env bash
# Praat 6.1.38 as parselmouth 0.4.7 builds it for its Windows wheel, and RNNoise's sources.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

out="$WORK/praat"
src="$(unpack "$(fetch parselmouth)")"
# As in build_praat.sh: 100 entries in a list only Praat's GUI uses, not 10000.
sed -i 's/^#define praat_MAXNUM_OBJECTS 10000 /#define praat_MAXNUM_OBJECTS 100 /' "$src/praat/sys/praat.h"
grep -q '^#define praat_MAXNUM_OBJECTS 100 ' "$src/praat/sys/praat.h"
rm -rf "$out"; mkdir -p "$out/lib"
# parselmouth's own options for MSVC (its top CMakeLists.txt)
# with dashes: MSYS2 takes an option with a slash for a path
flags="-permissive- -Zc:inline -utf-8 -D_CRT_SECURE_NO_WARNINGS -DUNICODE -DNOMINMAX -d2FH4-"
quiet "$out/configure.log" cmake -S "$(native "$HERE/praat")" -B "$(native "$out/cmake")" "${STATIC[@]}" \
  -DPARSELMOUTH_DIR="$(native "$src")" -DCMAKE_C_FLAGS="$flags" -DCMAKE_CXX_FLAGS="$flags -EHsc"
quiet "$out/build.log" cmake --build "$(native "$out/cmake")" --target praat fmt -j "$(jobs)"
find "$out/cmake" \( -name praat.lib -o -name fmt.lib \) -exec cp {} "$out/lib/" \;
cp -r "$src" "$out/source"
rm -rf "$out/cmake"
ls -l "$out/lib"

# RNNoise's sources, with the header its release leaves out: nothing in that script is only for Linux.
bash "$HERE/build_rnnoise.sh" --force
