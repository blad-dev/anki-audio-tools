"""Write tests/goldens/graph.json: the original's graph postprocessing, for tests/graph.rs.

The expected values come from the original add-on's own code (tag original-1.9:
prosody_settings.py, prosody_types.py, prosody_praat.py), run on raw Praat series, so
snappy_ops::graph must match it exactly (F-GRA-11). The raw series are inputs here, so the
goldens hold on every platform. Run from the repository root:

    .venv/bin/python engine/crates/ops/tests/make_graph_goldens.py

It needs the tag original-1.9 (git archive) and parselmouth 0.4.7 (requirements-dev.txt).
"""

from __future__ import annotations

import atexit
import dataclasses
import io
import itertools
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
from pathlib import Path

import parselmouth

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
FIXTURES = ROOT / "engine/crates/praat/tests/fixtures"
PACKAGE = "anki_audio_quick_editor"


def original() -> types.SimpleNamespace:
    """The original's modules from tag original-1.9, imported without the add-on's __init__ (no Anki)."""
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "original-1.9", f"addon/{PACKAGE}"], check=True, capture_output=True
    ).stdout
    target = Path(tempfile.mkdtemp(prefix="snappy-graph-goldens-"))
    atexit.register(shutil.rmtree, target, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(target / "addon" / PACKAGE)]
    sys.modules[PACKAGE] = package
    from anki_audio_quick_editor import prosody_praat, prosody_settings, prosody_types
    from anki_audio_quick_editor.audio_state import AudioProcessingConfig

    return types.SimpleNamespace(
        praat=prosody_praat, settings=prosody_settings, types=prosody_types, Config=AudioProcessingConfig
    )


def config(orig: types.SimpleNamespace, settings: dict[str, object]) -> object:
    return dataclasses.replace(orig.Config(), **{f"graph_{k}": v for k, v in settings.items()})


def options(orig: types.SimpleNamespace, settings: dict[str, object]) -> dict[str, object]:
    o = orig.settings.resolve_analysis_options(config(orig, settings))
    return {
        "time_step_s": o.time_step_s,
        "pitch_floor_hz": o.pitch_floor_hz,
        "pitch_ceiling_hz": o.pitch_ceiling_hz,
        "max_number_of_candidates": o.max_number_of_candidates,
        "silence_threshold": o.silence_threshold,
        "voicing_threshold": o.voicing_threshold,
        "octave_cost": o.octave_cost,
        "octave_jump_cost": o.octave_jump_cost,
        "voiced_unvoiced_cost": o.voiced_unvoiced_cost,
        "smooth_window": o.smooth_window,
    }


def expected(orig: types.SimpleNamespace, settings: dict[str, object], raw: dict[str, list[float]]) -> dict:
    """What analyze_with_praat builds from these series, as columns (voiced is pitch != null)."""
    points = [
        orig.praat._point(t, f, raw["intensity_times"], raw["intensity_values"])
        for t, f in zip(raw["pitch_times"], raw["pitch_values"], strict=True)
    ]
    track = orig.types.build_prosody_track(
        duration_ms=0,
        points=orig.settings.postprocess_points(points, config(orig, settings)),
        source_filename="",
        analyzer_name="praat-parselmouth",
    )
    payload = track.to_payload()
    for _, pitch, _, voiced in payload["points"]:
        assert voiced == (pitch is not None)
    return {
        "pitch_min_hz": payload["pitchMinHz"],
        "pitch_max_hz": payload["pitchMaxHz"],
        "times_ms": [p[0] for p in payload["points"]],
        "pitch_hz": [p[1] for p in payload["points"]],
        "intensity": [p[2] for p in payload["points"]],
    }


def praat_series(orig: types.SimpleNamespace, path: Path, settings: dict[str, object]) -> dict[str, list[float]]:
    """The raw series, as analyze_with_praat computes them; checked against its full run."""
    o = orig.settings.resolve_analysis_options(config(orig, settings))
    sound = parselmouth.Sound(str(path))
    pitch = sound.to_pitch_ac(
        time_step=o.time_step_s,
        pitch_floor=o.pitch_floor_hz,
        max_number_of_candidates=o.max_number_of_candidates,
        silence_threshold=o.silence_threshold,
        voicing_threshold=o.voicing_threshold,
        octave_cost=o.octave_cost,
        octave_jump_cost=o.octave_jump_cost,
        voiced_unvoiced_cost=o.voiced_unvoiced_cost,
        pitch_ceiling=o.pitch_ceiling_hz,
    )
    intensity = sound.to_intensity(minimum_pitch=o.pitch_floor_hz, time_step=o.time_step_s)
    raw = {
        "pitch_times": [float(t) for t in pitch.xs()],
        "pitch_values": [float(f) for f in pitch.selected_array["frequency"]],
        "intensity_times": [float(t) for t in intensity.xs()],
        "intensity_values": [float(v) for v in intensity.values[0]],
    }
    orig.praat.probe_duration_ms = lambda _path, _config: 0
    full = orig.praat.analyze_with_praat(path, config(orig, settings)).to_payload()
    mine = expected(orig, settings, raw)
    assert mine["times_ms"] == [p[0] for p in full["points"]]
    assert mine["pitch_hz"] == [p[1] for p in full["points"]]
    assert mine["intensity"] == [p[2] for p in full["points"]]
    return raw


DEFAULT = {
    "voice_range": "general",
    "recording_condition": "auto",
    "smoothness": "balanced",
    "voice_lock": "balanced",
    "connect_short_dropouts_ms": 240,
}

# Real Praat series: every smoothness (window 1, 3, 5) and the dropout range's ends.
PRAAT_CASES = [
    ("vertrag_16k_mono.wav", {}),
    ("vertrag_16k_mono.wav", {"smoothness": "very_smooth"}),
    ("vertrag_16k_mono.wav", {"smoothness": "smooth", "connect_short_dropouts_ms": 0}),
    ("vertrag_22k_mono.flac", {"smoothness": "raw", "voice_range": "child", "recording_condition": "studio"}),
    ("vertrag_22k_mono.flac", {"smoothness": "smooth", "connect_short_dropouts_ms": 500, "voice_lock": "loose"}),
    ("vertrag_44k_stereo.mp3", {"smoothness": "very_smooth", "voice_range": "bass", "recording_condition": "noisy"}),
    ("vertrag_44k_stereo.mp3", {"voice_lock": "stable", "recording_condition": "very_noisy"}),
]


def synthetic_cases() -> list[tuple[str, dict[str, object], dict[str, list[float]]]]:
    t = [i * 0.01 + 0.005 for i in range(12)]
    voiced = [100.0, 110.0, 0.0, 0.0, 130.0, 0.0, 0.0, 0.0, 0.0, 0.0, 160.0, 170.0]
    ramp = [40.0 + 2.5 * i for i in range(12)]
    return [
        ("empty", {}, {"pitch_times": [], "pitch_values": [], "intensity_times": [], "intensity_values": []}),
        (
            "one frame",
            {},
            {
                "pitch_times": [0.0125],
                "pitch_values": [123.125],
                "intensity_times": [0.0125],
                "intensity_values": [60.0],
            },
        ),
        (
            "all unvoiced",
            {},
            {"pitch_times": t, "pitch_values": [0.0] * 12, "intensity_times": t, "intensity_values": ramp},
        ),
        (
            "no intensity frames",
            {},
            {"pitch_times": t, "pitch_values": voiced, "intensity_times": [], "intensity_values": []},
        ),
        (
            "flat intensity",
            {"smoothness": "smooth"},
            {"pitch_times": t, "pitch_values": voiced, "intensity_times": t, "intensity_values": [55.0] * 12},
        ),
        # gaps of 30 ms (filled) and 70 ms (filled only from 70 up), edges unvoiced, window 5
        (
            "gaps at 40 ms",
            {"smoothness": "very_smooth", "connect_short_dropouts_ms": 40},
            {"pitch_times": t, "pitch_values": voiced, "intensity_times": t, "intensity_values": ramp},
        ),
        (
            "gaps at 70 ms",
            {"smoothness": "smooth", "connect_short_dropouts_ms": 70},
            {"pitch_times": t, "pitch_values": voiced, "intensity_times": t, "intensity_values": ramp},
        ),
        (
            "leading and trailing gaps",
            {"connect_short_dropouts_ms": 500},
            {
                "pitch_times": t,
                "pitch_values": [0.0, 0.0, *voiced[2:10], 0.0, 0.0],
                "intensity_times": t,
                "intensity_values": ramp,
            },
        ),
        # halfway times (round half to even), intensity frames halfway between pitch frames (first wins)
        (
            "ties",
            {"smoothness": "smooth"},
            {
                "pitch_times": [0.0005, 0.0015, 0.0025, 0.0035, 0.0045, 0.0055],
                "pitch_values": [100.125, 100.375, 0.0, 200.625, 200.875, 201.0],
                "intensity_times": [0.0, 0.001, 0.002, 0.003, 0.004, 0.005, 0.006],
                "intensity_values": [30.0, 31.0, 35.0, 33.0, 80.0, 81.0, 20.0],
            },
        ),
        (
            "unsorted intensities",
            {},
            {
                "pitch_times": t[:6],
                "pitch_values": voiced[:6],
                "intensity_times": t[:6],
                "intensity_values": [70.0, 50.0, 90.0, 20.0, 60.0, 65.0],
            },
        ),
    ]


def main() -> None:
    orig = original()
    values = {
        "voice_range": ["bass", "low", "general", "high", "child"],
        "recording_condition": ["auto", "very_noisy", "noisy", "normal", "clean", "studio"],
        "smoothness": ["raw", "balanced", "smooth", "very_smooth"],
        "voice_lock": ["loose", "balanced", "stable"],
    }
    all_options = []
    for combo in itertools.product(*values.values()):
        settings = {**DEFAULT, **dict(zip(values, combo, strict=True))}
        all_options.append({"settings": settings, "options": options(orig, settings)})
    cases = []
    for name, overrides in PRAAT_CASES:
        settings = {**DEFAULT, **overrides}
        raw = praat_series(orig, FIXTURES / name, settings)
        cases.append({"name": name, "settings": settings, **raw, "expected": expected(orig, settings, raw)})
    for name, overrides, raw in synthetic_cases():
        settings = {**DEFAULT, **overrides}
        cases.append({"name": name, "settings": settings, **raw, "expected": expected(orig, settings, raw)})
    out = HERE / "goldens" / "graph.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"options": all_options, "cases": cases}) + "\n")
    print(f"graph goldens: {len(all_options)} option sets, {len(cases)} cases -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
