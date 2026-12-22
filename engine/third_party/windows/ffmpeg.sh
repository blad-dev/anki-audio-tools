#!/usr/bin/env bash
# FFmpeg 8.1.1 with LAME, libogg, libvorbis and libopus, and the ffmpeg and ffprobe of the tests.
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

prefix="$WORK/prefix"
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
# A table that is empty in this build, which only GNU C allows: one entry for no codec.
sed -i 's/^\(static const CodedBitstreamType \*const cbs_type_table\[\] = {\)/\1 \&(const CodedBitstreamType){ .codec_id = AV_CODEC_ID_NONE },/' \
  "$src/libavcodec/cbs.c"
grep -q 'cbs_type_table.*AV_CODEC_ID_NONE' "$src/libavcodec/cbs.c"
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
  quiet "$WORK/ffmpeg-make.log" make -k -j"$(jobs)"
  quiet "$WORK/ffmpeg-install.log" make install
)
ls -l "$prefix/lib" "$prefix/bin"
