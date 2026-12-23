"""The corpus of SPEC §8.3: every clip of manifest.json, made from a few real recordings by our FFmpeg 8.1.4.

The clips are made anew instead of stored: old and new add-on get the same files, whatever their exact bytes are.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import shutil
import subprocess
import wave
from array import array
from pathlib import Path

from tests.e2e.language_contours import write_contour

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))
RATE = 48_000


def build(folder: Path, ffmpeg: Path) -> dict[str, Path]:
    """Every clip of the corpus in ``folder``, by its name in the manifest."""
    sources = {}
    for name, source in MANIFEST["sources"].items():
        path = ROOT / source["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError(f"{path} is not the file the manifest names")
        sources[name] = path
    clips = {}
    for name, clip in MANIFEST["clips"].items():
        clips[name] = target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if "copy" in clip:
            shutil.copyfile(sources[clip["copy"]], target)
        elif "bytes" in clip:
            target.write_bytes({"empty": b"", "text": b"This is no audio file.\n" * 40}[clip["bytes"]])
        elif "damage" in clip:
            target.write_bytes(_damaged(clips[clip["damage"]].read_bytes(), clip["how"]))
        else:
            source = sources[clip["from"]] if "from" in clip else None
            if "shape" in clip:
                source = _shaped(clip["shape"], source, folder / "shaped.wav", ffmpeg)
            _run(ffmpeg, "-i", source, "-map_metadata", "-1", *clip["encode"].split(), target)
    (folder / "shaped.wav").unlink(missing_ok=True)
    return clips


def _run(ffmpeg: Path, *args: object) -> None:
    subprocess.run([str(ffmpeg), "-v", "error", "-y", *map(str, args)], check=True)


def _damaged(data: bytes, how: str) -> bytes:
    if how == "truncated":
        return data[: len(data) * 3 // 5]
    rng, damaged = random.Random(1), bytearray(data)
    for _ in range(40):
        damaged[rng.randrange(len(data) // 10, len(data))] ^= 0xFF
    return bytes(damaged)


def _shaped(shape: str, source: Path | None, target: Path, ffmpeg: Path) -> Path:
    if source is None:
        write_contour(target, "zh_tone3")
        return target
    _run(ffmpeg, "-i", source, "-ac", 1, "-ar", RATE, "-c:a", "pcm_s16le", target)
    with wave.open(str(target), "rb") as reader:
        samples = array("h", reader.readframes(reader.getnframes()))
    rng = random.Random(1)
    if shape == "short":
        middle = len(samples) // 2
        samples = samples[middle : middle + RATE // 10]
    elif shape == "ten_minutes":
        samples = (samples * (600 * RATE // len(samples) + 1))[: 600 * RATE]
    elif shape == "silent":
        samples = array("h", bytes(2 * len(samples)))
    elif shape == "clipped":
        samples = array("h", (max(-32768, min(32767, value * 12)) for value in samples))
    elif shape == "white_noise":
        samples = array("h", (max(-32768, min(32767, value + rng.randint(-2500, 2500))) for value in samples))
    elif shape == "music":
        samples = array("h", (max(-32768, min(32767, value + _chord(at / RATE))) for at, value in enumerate(samples)))
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(samples.tobytes())
    return target


def _chord(at: float) -> int:
    notes = ((220.0, 277.2, 329.6), (196.0, 246.9, 293.7))[int(at * 2) % 2]
    return round(sum(900 * math.sin(2 * math.pi * hz * at) for hz in notes) * math.exp(-2 * (at * 2 % 1)))
