# Shared helpers of the third_party build scripts (sourced, not run).
# Sets HERE, TARGET, BUILD, DOWNLOADS, WORK; defines jobs, sha256, fetch and unpack.
# shellcheck shell=bash

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MACHINE="$(uname -m)"; [[ "$MACHINE" == "arm64" ]] && MACHINE="aarch64"  # Rust's name, as build.rs expects
TARGET="${TARGET:-$MACHINE-$(uname -s | tr '[:upper:]' '[:lower:]')}"
BUILD="$HERE/build"
DOWNLOADS="$BUILD/downloads"
WORK="$BUILD/$TARGET"

jobs() { getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
# stamp_of "name1 name2" file... -> hash of those sources.lock lines and files: a build is
# redone when its own inputs change, not when another library is pinned.
stamp_of() {
  local names="$1"; shift
  { grep -E "^(${names// /|}) " "$HERE/sources.lock"; cat "$HERE/common.sh" "$@"; } \
    | (command -v sha256sum >/dev/null && sha256sum || shasum -a 256) | cut -d' ' -f1
}

fetch() { # name in sources.lock -> path of the verified archive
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
