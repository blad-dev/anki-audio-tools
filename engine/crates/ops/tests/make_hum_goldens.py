"""Write tests/goldens/hum.json and hum_*.pcm: what the original's Pitch Hum makes of made-up frames, for tests/hum.rs.

The original's own code (tag original-1.9: audio_pitch_hum_frames.py, audio_pitch_hum_synthesis.py) runs here on frames that
have everything the synthesis treats on its own: a short island, an octave spike, a break that is bridged and one that
is not, loud and faint voice. It needs neither Praat nor FFmpeg, and the inputs are in the goldens, so they hold on
every platform. Run from the repository root:

    .venv/bin/python engine/crates/ops/tests/make_hum_goldens.py
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PACKAGE = "anki_audio_quick_editor"
RANGE_HZ = (75.0, 500.0)
DURATION_S = 0.93


def original(target: Path) -> types.SimpleNamespace:
    """The original's modules from tag original-1.9, imported without the add-on's __init__ (no Anki)."""
    git = ["git", "-C", str(ROOT), "archive", "original-1.9", f"addon/{PACKAGE}"]
    with tarfile.open(fileobj=io.BytesIO(subprocess.run(git, check=True, capture_output=True).stdout)) as tar:
        tar.extractall(target, filter="data")
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(target / "addon" / PACKAGE)]
    sys.modules[PACKAGE] = package
    from anki_audio_quick_editor import audio_pitch_hum_frames, audio_pitch_hum_synthesis

    return types.SimpleNamespace(frames=audio_pitch_hum_frames, synthesis=audio_pitch_hum_synthesis)


def pitch(index: int) -> float:
    if index in (3, 4) or 7 <= index <= 30 or 36 <= index <= 50 or index >= 67:
        return round((880.0 if index == 15 else 180.0 + 3.7 * (index % 23)) + (index % 3) * 1.3, 3)
    return 0.0


def main() -> None:
    times = [round(0.005 + 0.01 * index + 0.0003 * (index % 4), 6) for index in range(84)]
    raw = {
        "duration_s": DURATION_S,
        "range_hz": RANGE_HZ,
        "pitch_times": times,
        "pitch_values": [pitch(index) for index in range(len(times))],
        "intensity_times": [round(0.02 + 0.016 * index, 6) for index in range(50)],
        "intensity_values": [
            round(74.0 - (index * 7 % 23) - (18.0 if 20 < index < 26 else 0.0), 3) for index in range(50)
        ],
    }
    # Not as long as the clip, and its farthest sample is below zero.
    sine = [((index * 37) % 2001 - 1200) / 1000 for index in range(19_000)]
    with tempfile.TemporaryDirectory() as directory:
        orig = original(Path(directory))
        for name, loudness in (("", raw["intensity_values"]), ("_no_intensity", [])):
            frames = orig.frames.sanitize_pitch_hum_frames(
                [
                    orig.frames.PitchHumFrame(
                        time_s=time_s,
                        pitch_hz=hz if hz > 0 else None,
                        intensity_db=orig.synthesis.nearest_intensity(time_s, raw["intensity_times"], loudness),
                    )
                    for time_s, hz in zip(times, raw["pitch_values"], strict=True)
                ],
                pitch_floor_hz=RANGE_HZ[0],
                pitch_ceiling_hz=RANGE_HZ[1],
            )
            direct = orig.synthesis.synthesize_pitch_hum_pcm(frames, DURATION_S)
            tier = orig.synthesis.synthesize_pitch_tier_pcm(types.SimpleNamespace(values=[sine]), frames, DURATION_S)
            for mode, pcm in (("direct", direct), ("pitch_tier", tier)):
                if name and mode == "pitch_tier":
                    continue
                (HERE / "goldens" / f"hum_{mode}{name}.pcm").write_bytes(pcm.tobytes())
                print(mode, name, len(pcm), max(map(abs, pcm)))
    (HERE / "goldens" / "hum.json").write_text(json.dumps(raw) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
