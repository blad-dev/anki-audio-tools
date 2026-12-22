#!/usr/bin/env bash
# Writes goldens/silero_in.wav (real speech with pauses in noise of three levels) and goldens/silero.txt: what the
# original's `sherpa-onnx-vad` prints for it, at each level's settings; goldens/silero_out.wav is what it writes at the
# last ones. Needs ffmpeg and Linux x86_64 with python3. Usage, from the repository root:
#   engine/crates/neural/tests/make_silero_goldens.sh <an empty folder to work in>
set -euo pipefail
work="$(cd "$1" && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
python3 -m pip download -q --no-deps --dest "$work" sherpa-onnx-bin==1.13.2 sherpa-onnx-core==1.13.2
for wheel in "$work"/*.whl; do python3 -m zipfile -e "$wheel" "$work"; done
vad="$(find "$work" -name sherpa-onnx-vad)"
chmod +x "$vad"

clip="$root/tests/e2e/fixtures/audio/forvo_Vertrag.ogg"
pause() { echo "anoisesrc=d=$1:a=$2:c=pink:s=7:r=16000,aformat=sample_fmts=fltp:channel_layouts=mono"; }
ffmpeg -loglevel error -y -i "$clip" -i "$here/goldens/dpdfnet_in.wav" -bitexact -filter_complex "
  [0:a]aresample=16000,aformat=sample_fmts=fltp:channel_layouts=mono,asplit=3[a][b][c];
  [1:a]aresample=16000,aformat=sample_fmts=fltp:channel_layouts=mono[d];
  $(pause 0.9 0.0005)[p]; $(pause 0.25 0.002)[q]; $(pause 1.3 0.02)[r];
  [a][p][b][q][d][r][c]concat=n=7:v=0:a=1" -codec:a pcm_s16le "$here/goldens/silero_in.wav"

: >"$here/goldens/silero.txt"
while read -r threshold silence speech; do
  echo "$threshold $silence $speech" >>"$here/goldens/silero.txt"
  (cd "$work" && cp "$root"/engine/third_party/build/x86_64-linux/silero_vad.onnx . &&
    LD_LIBRARY_PATH="$work/sherpa_onnx/lib" "$vad" --silero-vad-model=silero_vad.onnx \
      "--silero-vad-threshold=$threshold" "--silero-vad-min-silence-duration=$silence" \
      "--silero-vad-min-speech-duration=$speech" --vad-num-threads=1 --print-args=false \
      "$here/goldens/silero_in.wav" out.wav) 2>&1 | grep -e ' -- ' >>"$here/goldens/silero.txt"
done <<'SETTINGS'
0.55 0.7 0.12
0.5 0.45 0.1
0.02 0.01 0.01
0.85 0.15 0.04
SETTINGS
cp "$work/out.wav" "$here/goldens/silero_out.wav"
