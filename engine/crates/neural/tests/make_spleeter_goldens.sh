#!/usr/bin/env bash
# Writes goldens/spleeter.wav: parts of what the original's `sherpa-onnx-offline-source-separation` makes of the clip that
# tests/spleeter.rs builds from goldens/deep_filter_in.wav, with silence around it (see NOTES.md). Needs Linux x86_64 with
# python3 and build_sherpa.sh's models. Usage, from the repository root:
#   engine/crates/neural/tests/make_spleeter_goldens.sh <an empty folder to work in>
set -euo pipefail
work="$(cd "$1" && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
models="$(cd "$here/../../../.." && pwd)/engine/third_party/build/x86_64-linux"
python3 -m pip download -q --no-deps --dest "$work" sherpa-onnx-bin==1.13.2 sherpa-onnx-core==1.13.2
for wheel in "$work"/*.whl; do python3 -m zipfile -e "$wheel" "$work"; done
program="$(find "$work" -name sherpa-onnx-offline-source-separation)"
chmod +x "$program"
python3 - "$here/goldens" "$work" "$program" "$models" <<'P'
import array, os, subprocess, sys, wave
goldens, work, program, models = sys.argv[1:]
with wave.open(f"{goldens}/deep_filter_in.wav") as file:
    speech = array.array("h", file.readframes(file.getnframes()))
LENGTH, BEFORE, HOP = 570_001, 3072, 1024
clip = array.array("h")
for i in range(LENGTH):
    clip.append(speech[i % len(speech)])
    clip.append(speech[(i + 50_000) % len(speech)] >> 1)
after = -(BEFORE + LENGTH) % HOP + BEFORE
with wave.open(f"{work}/in.wav", "wb") as file:
    file.setparams((2, 2, 44100, 0, "NONE", ""))
    file.writeframes(bytes(4 * BEFORE) + clip.tobytes() + bytes(4 * after))
subprocess.run(
    [program, f"--spleeter-vocals={models}/spleeter_vocals.onnx",
     f"--spleeter-accompaniment={models}/spleeter_accompaniment.onnx", f"--input-wav={work}/in.wav",
     f"--output-vocals-wav={work}/vocals.wav", f"--output-accompaniment-wav={work}/rest.wav", "--num-threads=1"],
    env={**os.environ, "LD_LIBRARY_PATH": f"{work}/sherpa_onnx/lib"}, check=True, stderr=subprocess.DEVNULL)
with wave.open(f"{work}/vocals.wav") as file:
    file.setpos(BEFORE)
    vocals = file.readframes(LENGTH)
assert len(vocals) == 4 * LENGTH
with wave.open(f"{goldens}/spleeter.wav", "wb") as file:
    file.setparams((2, 2, 44100, 0, "NONE", ""))
    for start in (0, 510_000, LENGTH - 20_000):  # the start, where the models' stretches meet, the end
        file.writeframes(vocals[4 * start : 4 * (start + 20_000)])
P
