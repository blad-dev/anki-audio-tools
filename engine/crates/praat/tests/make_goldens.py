"""Write the Praat goldens that tests/goldens.rs compares the engine's Praat against.

They come from parselmouth 0.4.7, the Praat the original add-on used (SPEC D7, §8.3:
pitch and intensity equal within 1e-9 relative). Run from the repository root:

    .venv/bin/python engine/crates/praat/tests/make_goldens.py [--fixtures] [--out DIR]

Praat's results depend on the platform: where the compiler fuses multiply-adds (clang on
arm64), frame centres can round to the neighbouring sample. The committed goldens are from
Linux x86_64; CI writes them anew with the wheel of each other platform (--out) and points
tests/goldens.rs there with SNAPPY_PRAAT_GOLDENS.

--fixtures first rewrites tests/fixtures/ from tests/e2e/fixtures/audio/forvo_Vertrag.ogg
with the system ffmpeg (needs libmp3lame). The fixtures cover each of Praat's own readers
(WAV, FLAC, MP3); Ogg and m4a are what Praat cannot read, so the engine decodes them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import parselmouth

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SOURCE = ROOT / "tests/e2e/fixtures/audio/forvo_Vertrag.ogg"

FIXTURES = {
    "vertrag_16k_mono.wav": ["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"],
    "vertrag_22k_mono.flac": ["-ac", "1", "-ar", "22050", "-c:a", "flac"],
    "vertrag_44k_stereo.mp3": ["-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "96k"],
}

# The original's profiles (original: prosody_settings.py): default, and two corners.
PARAMS = {
    # general range, normal condition, balanced lock, balanced smoothness
    "default": {
        "time_step": 0.01, "pitch_floor": 75.0, "pitch_ceiling": 500.0,
        "silence_threshold": 0.03, "voicing_threshold": 0.45,
        "octave_cost": 0.01, "octave_jump_cost": 0.35, "voiced_unvoiced_cost": 0.14,
    },
    # child range, studio condition, stable lock, raw smoothness
    "child_studio_stable_raw": {
        "time_step": 0.005, "pitch_floor": 150.0, "pitch_ceiling": 1000.0,
        "silence_threshold": 0.01, "voicing_threshold": 0.32,
        "octave_cost": 0.02, "octave_jump_cost": 0.60, "voiced_unvoiced_cost": 0.25,
    },
    # bass range, noisy condition, loose lock, very smooth
    "bass_noisy_loose_very_smooth": {
        "time_step": 0.02, "pitch_floor": 50.0, "pitch_ceiling": 300.0,
        "silence_threshold": 0.05, "voicing_threshold": 0.55,
        "octave_cost": 0.005, "octave_jump_cost": 0.20, "voiced_unvoiced_cost": 0.08,
    },
}

SYNTHETIC_RATE = 8000.0


def synthetic() -> np.ndarray:
    """Two channels of sawtooth segments; tests/goldens.rs builds the same samples.

    Every value is (n % period) / period - 0.5, times a power of two: exact in both languages.
    """
    segments = [(50, 1.0, 2400), (40, 1.0, 2400), (0, 0.0, 1600), (64, 0.5, 3200)]
    left: list[float] = []
    for period, amplitude, length in segments:
        for n in range(length):
            left.append(0.0 if period == 0 else ((n % period) / period - 0.5) * amplitude)
    first = np.array(left, dtype=np.float64)
    return np.stack([first, first * 0.25])


def analyse(sound: parselmouth.Sound) -> dict[str, object]:
    runs = {}
    for name, p in PARAMS.items():
        pitch = sound.to_pitch_ac(max_number_of_candidates=15, **p)
        intensity = sound.to_intensity(minimum_pitch=p["pitch_floor"], time_step=p["time_step"])
        runs[name] = {
            "params": p,
            "pitch_times": list(pitch.xs()),
            "pitch_frequencies": [float(f) for f in pitch.selected_array["frequency"]],
            "intensity_times": list(intensity.xs()),
            "intensity_values": [float(v) for v in intensity.values[0]],
        }
    values = sound.values
    return {
        "sound": {
            "channels": int(values.shape[0]),
            "frames": int(values.shape[1]),
            "sample_rate": float(sound.sampling_frequency),
            "xmin": float(sound.xmin),
            "xmax": float(sound.xmax),
            "channel_sums": [float(np.sum(c)) for c in values],
            "channel_sums_of_squares": [float(np.sum(c * c)) for c in values],
        },
        "runs": runs,
    }


def make_fixtures() -> None:
    for name, args in FIXTURES.items():
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(SOURCE), *args, "-map_metadata", "-1",
             str(HERE / "fixtures" / name)],
            check=True,
        )


def main() -> None:
    if "--fixtures" in sys.argv:
        make_fixtures()
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else HERE / "goldens"
    out.mkdir(parents=True, exist_ok=True)
    for name in FIXTURES:
        golden = analyse(parselmouth.Sound(str(HERE / "fixtures" / name)))
        (out / f"{name}.json").write_text(json.dumps(golden) + "\n")
    golden = analyse(parselmouth.Sound(synthetic(), sampling_frequency=SYNTHETIC_RATE))
    (out / "synthetic.json").write_text(json.dumps(golden) + "\n")
    print(f"praat goldens: parselmouth {parselmouth.VERSION}, Praat {parselmouth.PRAAT_VERSION}")


if __name__ == "__main__":
    main()
