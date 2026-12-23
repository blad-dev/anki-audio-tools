#!/usr/bin/env bash
# Writes goldens/rnnoise.wav: what the original's `rnnoise-cli` makes of goldens/deep_filter_in.wav.
# The program is built here from the original's own source and settings (original-1.9:scripts/rnnoise_cli/), out of the sources
# that third_party/build_rnnoise.sh unpacked. Usage, from the repository root:
#   engine/crates/neural/tests/make_rnnoise_goldens.sh <an empty folder to build in> [<another folder for the golden>]
# The committed golden is of Linux x86_64; CI writes it anew on Apple silicon, whose NEON code gives other numbers, and
# points the tests there with SNAPPY_PLATFORM_GOLDENS.
set -euo pipefail
work="$(cd "$1" && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
cp -rp "$(ls -d "$root"/engine/third_party/build/*/rnnoise | head -n 1)/." "$work/src"
git -C "$root" show original-1.9:scripts/rnnoise_cli/rnnoise_cli.c >"$work/rnnoise_cli.c"
(
  cd "$work/src"
  CFLAGS="-O2" CPPFLAGS="-Isrc" ./configure --disable-shared --enable-static >/dev/null
  make -j4 >/dev/null 2>&1
  cc -O2 -Iinclude -Isrc "$work/rnnoise_cli.c" .libs/librnnoise.a -lm -o "$work/rnnoise-cli"
)
python3 - "$here/goldens" "$work" "${2:-$here/goldens}" <<'E'
import subprocess, sys, wave
goldens, work, out = sys.argv[1:]
with wave.open(f"{goldens}/deep_filter_in.wav") as noisy:
    params = noisy.getparams()
    open(f"{work}/in.s16le", "wb").write(noisy.readframes(params.nframes))
subprocess.run([f"{work}/rnnoise-cli", "denoise", "--input", f"{work}/in.s16le", "--output", f"{work}/out.s16le"], check=True)
with wave.open(f"{out}/rnnoise.wav", "wb") as clean:
    clean.setparams(params)
    clean.writeframes(open(f"{work}/out.s16le", "rb").read())
E
