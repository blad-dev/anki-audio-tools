#!/usr/bin/env bash
# The Windows builds of what the engine links, with MSVC and the static C runtime: from the same pinned sources
# (sources.lock), into the same places (engine/third_party/build/x86_64-windows/) as the Linux and macOS scripts.
#
# Usage: windows/build.sh ffmpeg|praat|rnnoise|litert|sherpa ...
# Runs in MSYS2 with MSVC's environment (vcvars64.bat); needs cmake, ninja, nasm, make, pkgconf and git there.
#
# LiteRT and sherpa-onnx become DLLs that ship beside the engine: on Linux and macOS the symbols they both have are hidden
# inside one object each, which no Windows linker can do.
set -euo pipefail

export TARGET="x86_64-windows"
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
WINDOWS="$HERE/windows"
PATH="$(dirname "$(command -v cl)"):$PATH"  # MSYS2 has a `link` of its own
mkdir -p "$WORK"

native() { cygpath -m "$1"; }
STATIC=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=cl -DCMAKE_CXX_COMPILER=cl -DBUILD_SHARED_LIBS=OFF
  -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded -DCMAKE_POLICY_DEFAULT_CMP0091=NEW -DCMAKE_POLICY_VERSION_MINIMUM=3.5)

quiet() { # log command...: its output only if it fails
  local log="$1"; shift
  "$@" >"$log" 2>&1 || { tail -n 60 "$log" >&2; exit 1; }
}

cmake_install() { # name source prefix options...
  local name="$1" source="$2" prefix="$3"; shift 3
  quiet "$WORK/$name-configure.log" cmake -S "$(native "$source")" -B "$(native "$WORK/cmake/$name")" "${STATIC[@]}" \
    -DCMAKE_INSTALL_PREFIX="$(native "$prefix")" -DCMAKE_PREFIX_PATH="$(native "$prefix")" "$@"
  quiet "$WORK/$name-build.log" cmake --build "$(native "$WORK/cmake/$name")" -j "$(jobs)" --target install
}

dll() { # name exports.txt out archives...: a DLL with those functions, and its import library
  local name="$1" exports="$2" out="$3"; shift 3
  { echo "LIBRARY $name"; echo EXPORTS; tr -d '\r' <"$exports"; } >"$out/$name.def"
  printf '"%s"\n' "$@" >"$out/$name.rsp"
  quiet "$out/$name-link.log" link -NOLOGO -DLL -OPT:REF -OPT:ICF -DEF:"$(native "$out/$name.def")" \
    -OUT:"$(native "$out/lib/$name.dll")" -IMPLIB:"$(native "$out/lib/$name.lib")" @"$(native "$out/$name.rsp")" \
    advapi32.lib shell32.lib ole32.lib user32.lib shlwapi.lib setupapi.lib dbghelp.lib bcrypt.lib
}

ffmpeg() {
  local prefix="$WORK/prefix" src filters
  rm -rf "$prefix"; mkdir -p "$prefix/lib"
  src="$(unpack "$(fetch lame)")"
  cmake_install lame "$WINDOWS/lame" "$prefix" -DLAME_DIR="$(native "$src")"
  cmake_install libogg "$(unpack "$(fetch libogg)")" "$prefix" -DINSTALL_DOCS=OFF -DBUILD_TESTING=OFF
  cmake_install libvorbis "$(unpack "$(fetch libvorbis)")" "$prefix"
  cmake_install libopus "$(unpack "$(fetch libopus)")" "$prefix" -DOPUS_STATIC_RUNTIME=ON
  # FFmpeg makes `m.lib` of it, which MSVC has not
  sed -i 's/ -lm\b//g' "$prefix"/lib/pkgconfig/*.pc
  PKG_CONFIG_PATH="$(native "$prefix")/lib/pkgconfig"; export PKG_CONFIG_PATH

  # The components are the ones of build_ffmpeg.sh.
  eval "$(sed -n '/^DECODERS=/,/^list()/p' "$HERE/build_ffmpeg.sh")"
  src="$(unpack "$(fetch ffmpeg)")"
  (
    cd "$src"
    # shellcheck disable=SC2046,SC2153
    quiet "$WORK/ffmpeg-configure.log" ./configure --toolchain=msvc --prefix="$(native "$prefix")" \
      --pkg-config=pkgconf --pkg-config-flags=--static \
      --extra-cflags="-MT -I$(native "$prefix")/include" --extra-ldflags="-LIBPATH:$(native "$prefix")/lib" \
      --enable-static --disable-shared \
      --disable-autodetect --disable-everything --disable-doc --disable-network \
      --disable-debug --disable-swscale --enable-w32threads \
      --enable-ffmpeg --enable-ffprobe --disable-ffplay \
      --enable-libmp3lame --enable-libvorbis --enable-libopus --enable-protocol=file --enable-protocol=pipe \
      --enable-indev=lavfi \
      $(list decoder $DECODERS) $(list demuxer $DEMUXERS) $(list parser $PARSERS) \
      $(list encoder $ENCODERS) $(list muxer $MUXERS) $(list filter $FILTERS) \
      || { tail -n 60 ffbuild/config.log >&2; exit 1; }
    quiet "$WORK/ffmpeg-make.log" make -j"$(jobs)"
    quiet "$WORK/ffmpeg-install.log" make install
  )
  ls -l "$prefix/lib" "$prefix/bin"
}

praat() {
  local out="$WORK/praat" src
  src="$(unpack "$(fetch parselmouth)")"
  # As in build_praat.sh: 100 entries in a list only Praat's GUI uses, not 10000.
  sed -i 's/^#define praat_MAXNUM_OBJECTS 10000 /#define praat_MAXNUM_OBJECTS 100 /' "$src/praat/sys/praat.h"
  grep -q '^#define praat_MAXNUM_OBJECTS 100 ' "$src/praat/sys/praat.h"
  rm -rf "$out"; mkdir -p "$out/lib"
  # parselmouth's own options for MSVC (its top CMakeLists.txt)
  local flags="/permissive- /Zc:inline /utf-8 /D_CRT_SECURE_NO_WARNINGS /DUNICODE /DNOMINMAX /d2FH4-"
  quiet "$out/configure.log" cmake -S "$(native "$HERE/praat")" -B "$(native "$out/cmake")" "${STATIC[@]}" \
    -DPARSELMOUTH_DIR="$(native "$src")" -DCMAKE_C_FLAGS="$flags" -DCMAKE_CXX_FLAGS="$flags /EHsc"
  quiet "$out/build.log" cmake --build "$(native "$out/cmake")" --target praat fmt -j "$(jobs)"
  find "$out/cmake" \( -name praat.lib -o -name fmt.lib \) -exec cp {} "$out/lib/" \;
  cp -r "$src" "$out/source"
  rm -rf "$out/cmake"
  ls -l "$out/lib"
}

rnnoise() {
  # The header the release leaves out is written by build_rnnoise.sh, which needs nothing of Linux.
  bash "$HERE/build_rnnoise.sh" --force
}

litert() {
  local out="$WORK/litert" name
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
    -DCMAKE_CXX_FLAGS="/EHsc /DNOMINMAX"
  quiet "$out/build.log" cmake --build "$(native "$out/cmake")" --target litert_c -j "$(jobs)"
  local archives=()
  while IFS= read -r archive; do archives+=("$(native "$archive")"); done < <(find "$out/cmake" -name '*.lib')
  dll litert_c "$HERE/litert/exports.txt" "$out" "${archives[@]}"
  licenses
  rm -rf "$out/cmake" "$WORK/src/litert" "$WORK/src/tensorflow"
  ls -l "$out/lib"
}

licenses() { # as build_litert.sh collects them
  local OUT="$WORK/litert" litert="$WORK/src/litert" tensorflow="$WORK/src/tensorflow"
  eval "$(sed -n '/^for source in "\$litert"/,/^done$/p' "$HERE/build_litert.sh")"
}

sherpa() {
  local out="$WORK/sherpa" stem archives=()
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
}

for name in "$@"; do "$name"; done
