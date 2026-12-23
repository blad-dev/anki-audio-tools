"""Writes goldens/dpdfnet_in.wav and dpdfnet_12.wav: what the original's `dpdfnet` program makes of a real recording.

The program is the original's own Python source (original-1.9:scripts/dpdfnet_cli/lite_src), unmodified except that its input
comes from a 16 kHz WAV instead of from ffmpeg. Usage, from the repository root:
    uv run --python 3.13 --with ai-edge-litert==2.1.5 --with "numpy>=1.26,<3" --no-project \
        python engine/crates/neural/tests/make_dpdfnet_goldens.py <an empty folder to work in>
"""

import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
WORK = Path(sys.argv[1]).resolve()

archive = subprocess.run(
    ["git", "-C", ROOT, "archive", "original-1.9", "scripts/dpdfnet_cli/lite_src"], check=True, capture_output=True
).stdout
subprocess.run(["tar", "-x", "-C", WORK], input=archive, check=True)
sys.path.insert(0, str(WORK / "scripts/dpdfnet_cli/lite_src"))

import numpy as np  # noqa: E402
from dpdfnet_lite.audio import pcm16_safe  # noqa: E402
from dpdfnet_lite.model import build_interpreter, reset_interpreter  # noqa: E402
from dpdfnet_lite.pipeline import enhance_waveform  # noqa: E402

tools = next((ROOT / "engine/third_party/build").glob("*/prefix/bin"))
clip = ROOT / "tests/e2e/fixtures/audio/forvo_Vertrag.ogg"
noisy_wav = HERE / "goldens/dpdfnet_in.wav"
subprocess.run(
    [tools / "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", clip, "-ac", "1", "-ar", "16000", "-bitexact"]
    + ["-c:a", "pcm_s16le", noisy_wav],
    check=True,
)
with wave.open(str(noisy_wav)) as file:
    params = file.getparams()
    noisy = np.frombuffer(file.readframes(params.nframes), dtype="<i2").astype(np.float32) / 32768

model = next((ROOT / "engine/third_party/build").glob("*/dpdfnet4.tflite"))
interpreter = build_interpreter(model)
reset_interpreter(interpreter)
clean = pcm16_safe(enhance_waveform(noisy, interpreter, attn_limit_db=12.0)[0])
with wave.open(str(HERE / "goldens/dpdfnet_12.wav"), "wb") as file:
    file.setparams(params)
    file.writeframes(clean.tobytes())
