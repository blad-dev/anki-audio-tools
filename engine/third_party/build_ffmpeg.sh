#!/usr/bin/env bash
# Build the static FFmpeg 8.1.1 (with LAME, libogg, libvorbis and libopus) that the engine links.
#
# Sources are pinned in sources.lock by URL and sha256. The result goes to
#   engine/third_party/build/<target>/prefix/{include,lib,bin}
# where bin/ffmpeg and bin/ffprobe are built from the same libraries; tests
# use them to check that the engine writes the same bytes as the CLI.
#
# Usage: build_ffmpeg.sh [--force]     (TARGET=<name> overrides the folder)
# Works on Linux (manylinux_2_28 in CI) and macOS; Windows is a CI canary (msys2).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MACHINE="$(uname -m)"; [[ "$MACHINE" == "arm64" ]] && MACHINE="aarch64"  # Rust's name, as build.rs expects
TARGET="${TARGET:-$MACHINE-$(uname -s | tr '[:upper:]' '[:lower:]')}"
BUILD="$HERE/build"
DOWNLOADS="$BUILD/downloads"
WORK="$BUILD/$TARGET"
PREFIX="$WORK/prefix"
STAMP="$PREFIX/.stamp"

jobs() { getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }

stamp_value() { cat "$HERE/sources.lock" "$HERE/build_ffmpeg.sh" | (command -v sha256sum >/dev/null && sha256sum || shasum -a 256) | cut -d' ' -f1; }
if [[ "${1:-}" != "--force" && -f "$STAMP" && "$(cat "$STAMP")" == "$(stamp_value)" ]]; then
  echo "third_party: $PREFIX is up to date"
  exit 0
fi

fetch() { # name -> path of the verified archive
  local name="$1" line url sum file
  line="$(grep -E "^$name " "$HERE/sources.lock")"
  url="$(echo "$line" | cut -d' ' -f3)"
  sum="$(echo "$line" | cut -d' ' -f4)"
  file="$DOWNLOADS/$(basename "$url")"
  mkdir -p "$DOWNLOADS"
  if [[ ! -f "$file" ]] || [[ "$(sha256 "$file")" != "$sum" ]]; then
    curl -sSfL --retry 3 -o "$file.part" "$url"
    mv "$file.part" "$file"
  fi
  if [[ "$(sha256 "$file")" != "$sum" ]]; then
    echo "third_party: sha256 mismatch for $file" >&2
    exit 1
  fi
  echo "$file"
}

unpack() { # archive -> fresh source dir
  local archive="$1" dir
  dir="$WORK/src/$(basename "$archive" | sed -E 's/\.tar\.(gz|xz)$//')"
  rm -rf "$dir"
  mkdir -p "$WORK/src"
  tar -xf "$archive" -C "$WORK/src"
  echo "$dir"
}

rm -rf "$PREFIX"
mkdir -p "$PREFIX/bin"
export PATH="$PREFIX/bin:$PATH"
J="$(jobs)"

# nasm: FFmpeg's x86 assembly. Built from source so every platform uses the same version.
if [[ "$(uname -m)" == "x86_64" || "$(uname -m)" == "amd64" ]]; then
  src="$(unpack "$(fetch nasm)")"
  EXE=""; [[ "$(uname -s)" == MINGW* || "$(uname -s)" == MSYS* ]] && EXE=".exe"
  (cd "$src" && ./configure --prefix="$PREFIX" >/dev/null && make -j"$J" "nasm$EXE" >/dev/null \
    && install -m 755 "nasm$EXE" "$PREFIX/bin/nasm$EXE")
fi

src="$(unpack "$(fetch lame)")"
# LAME's configure leaves CFLAGS empty (-O0) unless given: encoding was 4x slower than distro builds.
(cd "$src" && CFLAGS="-O2" ./configure --prefix="$PREFIX" --enable-static --disable-shared --with-pic \
  --disable-frontend --disable-decoder --disable-gtktest >/dev/null && make -j"$J" >/dev/null && make install >/dev/null)

# libogg, libvorbis and libopus: the libvorbis and libopus encoders of F-OPS-04 (.ogg, .oga, .opus, .webm).
src="$(unpack "$(fetch libogg)")"
(cd "$src" && ./configure --prefix="$PREFIX" --enable-static --disable-shared --with-pic >/dev/null \
  && make -j"$J" >/dev/null && make install >/dev/null)
src="$(unpack "$(fetch libvorbis)")"
# configure adds -force_cpusubtype_ALL on macOS, which Apple Silicon toolchains reject.
sed -i.orig 's/-force_cpusubtype_ALL//g' "$src/configure"
(cd "$src" && ./configure --prefix="$PREFIX" --enable-static --disable-shared --with-pic \
  --with-ogg="$PREFIX" --disable-docs --disable-examples --disable-oggtest >/dev/null \
  && make -j"$J" >/dev/null && make install >/dev/null)
src="$(unpack "$(fetch libopus)")"
(cd "$src" && ./configure --prefix="$PREFIX" --enable-static --disable-shared --with-pic \
  --disable-doc --disable-extra-programs >/dev/null && make -j"$J" >/dev/null && make install >/dev/null)
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig"

# Exactly the components of SPEC §5.1 "Building the engine". lavfi/sine/null are for the
# test-only ffmpeg CLI (tone generation, decode checks); the engine never uses them.
DECODERS="aac aac_latm alac flac mp1 mp1float mp2 mp2float mp3 mp3float opus vorbis
  pcm_s8 pcm_u8 pcm_s16le pcm_s16be pcm_s24le pcm_s24be pcm_s32le pcm_s32be
  pcm_f32le pcm_f32be pcm_f64le pcm_f64be pcm_alaw pcm_mulaw adpcm_ms adpcm_ima_wav gsm_ms"
DEMUXERS="aac flac mp3 mov ogg wav matroska w64"
PARSERS="aac aac_latm flac mpegaudio opus vorbis"
ENCODERS="libmp3lame aac flac pcm_s16le pcm_s24le libvorbis libopus"
MUXERS="mp3 adts ipod mp4 wav flac ogg oga opus webm null"
FILTERS="atrim asetpts volume atempo concat asplit silencedetect loudnorm anullsrc aresample
  aformat anull sine"
list() { local kind="$1"; shift; for item in $*; do printf -- "--enable-%s=%s " "$kind" "$item"; done; }

src="$(unpack "$(fetch ffmpeg)")"
(
  cd "$src"
  # shellcheck disable=SC2046
  ./configure --prefix="$PREFIX" \
    --pkg-config-flags=--static \
    --extra-cflags="-I$PREFIX/include" --extra-ldflags="-L$PREFIX/lib" \
    --enable-static --disable-shared --enable-pic \
    --disable-autodetect --disable-everything --disable-doc --disable-network \
    --disable-debug --disable-swscale \
    --enable-ffmpeg --enable-ffprobe --disable-ffplay \
    --enable-libmp3lame --enable-libvorbis --enable-libopus --enable-protocol=file --enable-protocol=pipe --enable-indev=lavfi \
    $(list decoder $DECODERS) $(list demuxer $DEMUXERS) $(list parser $PARSERS) \
    $(list encoder $ENCODERS) $(list muxer $MUXERS) $(list filter $FILTERS) \
    >"$WORK/ffmpeg-configure.log"
  make -j"$J" >"$WORK/ffmpeg-make.log" 2>&1
  make install >/dev/null
)

stamp_value >"$STAMP"
echo "third_party: built $PREFIX"
