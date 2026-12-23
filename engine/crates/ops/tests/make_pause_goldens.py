"""Write tests/goldens/pauses.json: which pauses the original cuts, and how, for tests/pauses.rs.

The expected values come from the original add-on's own planning code (tag original-1.9: audio_pipeline.py), run on made-up
detector results, so snappy_ops::pauses must match it exactly (F-OPS-10, SPEC 8.3: identical intervals). Run from the
repository root:

    .venv/bin/python engine/crates/ops/tests/make_pause_goldens.py
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def original() -> types.ModuleType:
    source = subprocess.run(
        ["git", "-C", str(ROOT), "show", "original-1.9:addon/anki_audio_quick_editor/audio_pipeline.py"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    module = types.ModuleType("audio_pipeline")
    sys.modules[module.__name__] = module
    exec(compile(source, "audio_pipeline.py", "exec"), module.__dict__)
    return module


def pairs(items) -> list[list[int]]:
    return [[item.start_ms, item.end_ms] for item in items]


def main() -> None:
    pipeline = original()
    rng = random.Random(20261222)
    cases = []
    for index in range(400):
        duration_ms = rng.choice([0, 1, 40, 900, 2400, 10_000, 61_234])
        kind = rng.choice(["silence", "speech"])
        times = sorted(round(rng.uniform(-0.05, duration_ms / 1000 + 0.05), 6) for _ in range(2 * rng.randint(0, 9)))
        found = [list(pair) for pair in zip(times[::2], times[1::2], strict=True)]
        if found and rng.random() < 0.2:
            found.append([found[0][0], round(found[0][1] + 0.01, 6)])  # overlaps, out of order
        # silencedetect leaves the last silence open when the clip ends in it.
        open_end = kind == "silence" and bool(found) and rng.random() < 0.3
        min_silence_ms, min_speech_ms = rng.choice([450, 300, 140, 700, 1]), rng.choice([120, 100, 40, 1])
        volume_db, speed = rng.choice([(0.0, 1.0), (0.0, 1.0), (-15.0, 1.0), (0.0, 3.375), (7.5, 0.3)])
        if kind == "silence":
            lines = []
            for at, (start, end) in enumerate(found):
                lines.append(f"[silencedetect @ 0x1] silence_start: {start:.6f}")
                if not (open_end and at == len(found) - 1):
                    lines.append(f"[silencedetect @ 0x1] silence_end: {end:.6f} | silence_duration: {end - start:.6f}")
            silences = pipeline.parse_silencedetect_intervals("\n".join(lines), duration_ms)
        else:
            text = "\n".join(f"{start:.6f} -- {end:.6f}" for start, end in found)
            speech = pipeline.parse_silero_vad_speech_intervals(text, duration_ms)
            silences = pipeline.speech_intervals_to_silence_intervals(speech, duration_ms)
        merged = pipeline.merge_short_speech_gaps(silences, duration_ms, min_speech_ms=min_speech_ms)
        cut = pipeline.filter_silence_intervals_by_duration(merged, min_silence_ms=min_silence_ms)
        keep = pipeline.plan_pause_removal_timeline(duration_ms, cut)
        cases.append(
            {
                "duration_ms": duration_ms,
                "kind": kind,
                "found": [[s, None if open_end and at == len(found) - 1 else e] for at, (s, e) in enumerate(found)],
                "min_silence_ms": min_silence_ms,
                "min_speech_ms": min_speech_ms,
                "volume_db": volume_db,
                "speed": speed,
                "silences": pairs(silences),
                "cut": pairs(cut),
                "keep": pairs(keep),
                "script": pipeline.build_filter_complex_script(keep, volume_db=volume_db, speed=speed),
            }
        )
        del index
    (HERE / "goldens" / "pauses.json").write_text(json.dumps(cases, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
