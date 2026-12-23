"""Write tests/goldens/hum_*.flac: what the original's Pitch Hum makes of real speech, for tests/stdio.rs.

The original add-on's own code (tag original-1.9: audio_pitch_hum*.py) runs here with parselmouth 0.4.7, on the recordings
of crates/praat/tests/fixtures, up to the 16-bit WAV it gave to ffmpeg (F-OPS-19, F-OPS-20). Run from the repository
root:

    .venv/bin/python engine/crates/engine/tests/make_hum_goldens.py [--out DIR]

The committed goldens are of Linux x86_64. Praat's numbers, and so the hum, differ between platforms: CI writes them
anew on Apple silicon (--out) and points the tests there with SNAPPY_PLATFORM_GOLDENS.
"""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
import tempfile
import types
from pathlib import Path

import parselmouth
from parselmouth.praat import call

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
FIXTURES = ROOT / "engine/crates/praat/tests/fixtures"
FFMPEG = next(ROOT.glob("engine/third_party/build/*/prefix/bin/ffmpeg"))
OUT = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else HERE / "goldens"

# tests/stdio.rs hums the same files with the same settings.
CASES = {
    "default": ("vertrag_16k_mono.wav", {}),
    "bass": (
        "vertrag_44k_stereo.mp3",
        {
            "graph_voice_range": "bass",
            "graph_recording_condition": "noisy",
            "graph_smoothness": "raw",
            "graph_voice_lock": "loose",
        },
    ),
}


def original(directory: Path) -> types.SimpleNamespace:
    name = "addon/anki_audio_quick_editor"
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "original-1.9", name], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(directory, filter="data")
    package = types.ModuleType("anki_audio_quick_editor")  # its own __init__ needs Anki
    package.__path__ = [str(directory / name)]
    sys.modules[package.__name__] = package
    from anki_audio_quick_editor import audio_pitch_hum, audio_state, prosody_settings

    return types.SimpleNamespace(hum=audio_pitch_hum, state=audio_state, settings=prosody_settings)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory_name:
        directory = Path(directory_name)
        orig = original(directory)
        for case, (source, settings) in CASES.items():
            config = orig.state.AudioProcessingConfig.from_config(settings)
            options = orig.settings.resolve_analysis_options(config)
            sound = parselmouth.Sound(str(FIXTURES / source))
            frames = orig.hum._pitch_hum_frames(sound, config)
            duration_s = orig.hum._sound_duration_s(sound, frames)
            range_ = (options.time_step_s, options.pitch_floor_hz, options.pitch_ceiling_hz)
            tier = call(call(sound, "To Manipulation", *range_), "Extract pitch tier")
            sine = call(tier, "To Sound (sine)", orig.hum.HUM_SAMPLE_RATE)
            wav = directory / "hum.wav"
            for mode in ("direct", "pitch_tier"):
                if mode == "direct":
                    orig.hum._write_pitch_hum_wav(wav, frames, duration_s)
                else:
                    orig.hum._write_pitch_tier_hum_wav(wav, sine, frames, duration_s)
                golden = OUT / f"hum_{case}_{mode}.flac"
                flac = ["-c:a", "flac", "-compression_level", "12", str(golden)]
                subprocess.run([str(FFMPEG), "-v", "error", "-y", "-i", str(wav), "-bitexact", *flac], check=True)
                voiced = sum(frame.pitch_hz is not None for frame in frames)
                print(golden.name, golden.stat().st_size, f"{voiced} of {len(frames)} frames voiced")


if __name__ == "__main__":
    main()
