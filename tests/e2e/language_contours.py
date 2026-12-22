"""Vowel-like clips with a known pitch movement, for the language contour scenarios (F-GRA-12).

The pitch schedules and windows are the original's (tests/prosody_language_fixtures.py), the ones its editor
scenarios use. The original wrote the clips with parselmouth; here the standard library does, so CI needs neither
parselmouth nor numpy.
"""

from __future__ import annotations

import math
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RATE = 22_050
HARMONICS = (0.58, 0.26, 0.11, 0.05)


@dataclass(frozen=True)
class Contour:
    duration_ms: int
    f0: tuple[tuple[int, float], ...]  # (ms, Hz), linear in between
    windows: dict[str, tuple[int, int]]
    gap: tuple[int, int] | None = None  # silent
    weak: str | None = None  # a window at 35 % of the level


CONTOURS = {
    "ja_nakadaka": Contour(
        1500,
        ((0, 150), (320, 225), (820, 225), (1040, 145), (1500, 145)),
        {"pre_drop_high": (520, 820), "post_drop_low": (1120, 1420)},
    ),
    "ja_odaka_particle": Contour(
        1600,
        ((0, 150), (360, 225), (1160, 225), (1360, 145), (1600, 145)),
        {"word_high": (680, 1080), "particle_low": (1400, 1560)},
    ),
    "zh_tone2": Contour(900, ((0, 155), (260, 170), (900, 250)), {"early": (100, 280), "late": (620, 840)}),
    "zh_tone3": Contour(
        1100,
        ((0, 205), (500, 120), (1100, 210)),
        {"early": (100, 280), "trough": (430, 620), "late": (820, 1040)},
    ),
    "zh_tone4": Contour(800, ((0, 255), (220, 230), (800, 125)), {"early": (80, 220), "late": (580, 760)}),
    "vi_sac": Contour(900, ((0, 165), (260, 175), (900, 245)), {"early": (100, 280), "late": (620, 840)}),
    "vi_huyen": Contour(900, ((0, 195), (900, 130)), {"early": (100, 280), "late": (620, 840)}),
    "vi_hoi": Contour(
        1000,
        ((0, 180), (500, 115), (1000, 175)),
        {"early": (100, 280), "trough": (420, 580), "late": (760, 940)},
    ),
    "vi_nga": Contour(
        1000,
        ((0, 170), (360, 155), (560, 200), (1000, 245)),
        {"pre_break": (180, 360), "late": (800, 960)},
        gap=(430, 520),
    ),
    "vi_nang": Contour(
        800, ((0, 180), (460, 115), (800, 105)), {"early": (80, 220), "late_low": (440, 620)}, weak="late_low"
    ),
}


def _f0(contour: Contour, ms: float) -> float:
    for (left_ms, left_hz), (right_ms, right_hz) in zip(contour.f0, contour.f0[1:], strict=False):
        if ms <= right_ms:
            return left_hz + (right_hz - left_hz) * (ms - left_ms) / (right_ms - left_ms)
    return contour.f0[-1][1]


def _level(contour: Contour, ms: float) -> float:
    fade_ms = min(35.0, contour.duration_ms / 8)
    level = max(0.0, min(1.0, ms / fade_ms)) * max(0.0, min(1.0, (contour.duration_ms - ms) / fade_ms))
    if contour.gap and contour.gap[0] <= ms <= contour.gap[1]:
        return 0.0
    if contour.weak:
        start, end = contour.windows[contour.weak]
        if start <= ms <= end:
            level *= 0.35
    return level


def write_contour(path: Path, name: str) -> Contour:
    contour = CONTOURS[name]
    samples = array("h")
    phase = 0.0
    for index in range(round(SAMPLE_RATE * contour.duration_ms / 1000)):
        ms = index * 1000 / SAMPLE_RATE
        phase += 2 * math.pi * _f0(contour, ms) / SAMPLE_RATE
        value = sum(gain * math.sin(phase * order) for order, gain in enumerate(HARMONICS, 1))
        samples.append(round(32767 * 0.30 * _level(contour, ms) * value))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(samples.tobytes())
    return contour
