#!/usr/bin/env bash
# Unpack RNNoise 0.2 (pinned in sources.lock), whose sources crates/neural/build.rs compiles into the engine.
# The result is engine/third_party/build/<target>/rnnoise -> src/rnnoise-0.2.
#
# Usage: build_rnnoise.sh [--force]     (TARGET=<name> overrides the folder)
set -euo pipefail

# shellcheck source=common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OUT="$WORK/rnnoise"
STAMP="$WORK/.rnnoise.stamp"

stamp_value() { stamp_of "rnnoise" "$HERE/build_rnnoise.sh"; }
if [[ "${1:-}" != "--force" && -d "$OUT/src" && -f "$STAMP" && "$(cat "$STAMP")" == "$(stamp_value)" ]]; then
  echo "third_party: $OUT is up to date"
  exit 0
fi

src="$(unpack "$(fetch rnnoise)")"
# The release leaves out a header of Opus that its sources ask for; this is what the original's build wrote for it.
cat >"$src/src/os_support.h" <<'EOF'
#ifndef OS_SUPPORT_H
#define OS_SUPPORT_H
#include "common.h"
#define OPUS_CLEAR(dst, n) RNN_CLEAR((dst), (n))
#endif
EOF
rm -rf "$OUT"
ln -s "src/$(basename "$src")" "$OUT"
stamp_value >"$STAMP"
echo "third_party: unpacked $OUT"
