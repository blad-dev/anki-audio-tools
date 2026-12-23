"""Write tests/goldens/svg.json: graph images by the original's prosody_svg.py (tag original-1.9), for tests/svg.rs (F-BAT-04).

    .venv/bin/python engine/crates/ops/tests/make_svg_goldens.py
"""

from __future__ import annotations

import json
from pathlib import Path

from make_graph_goldens import HERE, original


def cases() -> list[dict]:
    graph = json.loads((HERE / "goldens/graph.json").read_text(encoding="utf-8"))
    speech = next(case["expected"] for case in graph["cases"] if any(case["expected"]["pitch_hz"]))
    times = [0, 10, 20, 30, 40, 50, 60, 70]
    pitch = [None, 110.0, 123.456, None, 200.5, None, 99.5, 180.0]
    intensity = [0.0, 0.125, 0.5, 1.0, 0.333333, 0.0, 0.99999, 0.25]
    drawn = {"times_ms": times, "pitch_hz": pitch, "intensity": intensity, "pitch_min_hz": 99.5, "pitch_max_hz": 200.5}
    silent = {**drawn, "pitch_hz": [None] * 8, "pitch_min_hz": None, "pitch_max_hz": None}
    flat = {**drawn, "pitch_hz": [120.0] * 8, "pitch_min_hz": 120.0, "pitch_max_hz": 120.0}
    empty = {"times_ms": [], "pitch_hz": [], "intensity": [], "pitch_min_hz": None, "pitch_max_hz": None}
    return [
        {"name": "speech", "source": "forvo_Vertrag.ogg", "duration_ms": max(speech["times_ms"]) + 25, "track": speech},
        {"name": "gaps", "source": "a&b <\"1'>.mp3", "duration_ms": 75, "track": drawn},
        {"name": "odd half", "source": "ö 音.wav", "duration_ms": 1999, "track": drawn},
        {"name": "seconds", "source": "a.wav", "duration_ms": 2001, "track": drawn},
        {"name": "minutes", "source": "a.wav", "duration_ms": 61_234, "track": drawn},
        {"name": "shorter than its frames", "source": "a.wav", "duration_ms": 45, "track": drawn},
        {"name": "no pitch", "source": "a.wav", "duration_ms": 80, "track": silent},
        {"name": "one pitch", "source": "a.wav", "duration_ms": 80, "track": flat},
        {"name": "no frames", "source": "a.wav", "duration_ms": 5, "track": empty},
        {"name": "no length", "source": "a.wav", "duration_ms": 0, "track": drawn},
    ]


def main() -> None:
    types = original().types
    from anki_audio_quick_editor.prosody_svg import render_prosody_svg  # noqa: PLC0415

    written = []
    for case in cases():
        track = case["track"]
        columns = {key: track[key] for key in ("times_ms", "pitch_hz", "intensity", "pitch_min_hz", "pitch_max_hz")}
        points = tuple(
            types.ProsodyPoint(time_ms=ms, pitch_hz=hz, intensity_db=None, intensity_norm=level, voiced=hz is not None)
            for ms, hz, level in zip(columns["times_ms"], columns["pitch_hz"], columns["intensity"], strict=True)
        )
        svg = render_prosody_svg(
            types.ProsodyTrack(
                duration_ms=case["duration_ms"],
                points=points,
                pitch_min_hz=columns["pitch_min_hz"],
                pitch_max_hz=columns["pitch_max_hz"],
                source_filename=case["source"],
                analyzer_name="praat-parselmouth",
            )
        )
        written.append({**case, "track": columns, "svg": svg.decode("utf-8")})
    path = HERE / "goldens/svg.json"
    path.write_text(json.dumps(written, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
