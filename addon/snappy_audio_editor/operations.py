"""Turns an editor operation and the config into an engine job; pure (SPEC §5.2).

Port of the original's AudioEditState speed rules, output naming and status texts.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .contracts import OUTPUT_FORMAT_VALUES
from .records import Record

_PRESERVABLE = frozenset({"mp3", "m4a", "aac", "wav", "flac", "ogg", "oga", "opus", "webm"})
_TRAILING_VISIBLE_EXTENSION_CHARS = ". \t\r\n\v\f"
_MAX_NAME = 120


class SpeedConfig(Record):
    __slots__ = ("max_speed", "min_speed", "speed_step")

    def __init__(self, speed_step: float = 1.5, min_speed: float = 0.2, max_speed: float = 5.0) -> None:
        self.speed_step = speed_step
        self.min_speed = min_speed
        self.max_speed = max_speed

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> SpeedConfig:
        return cls(
            speed_step=float(config.get("speed_step", 1.5)),
            min_speed=float(config.get("min_speed", 0.2)),
            max_speed=float(config.get("max_speed", 5.0)),
        )


class EditState(Record):
    """The accumulating edit state of a field (F-OPS-05); M0 has speed only."""

    __slots__ = ("speed",)

    def __init__(self, speed: float = 1.0) -> None:
        self.speed = speed

    def faster(self, config: SpeedConfig) -> EditState:
        return EditState(speed=round(min(config.max_speed, self.speed * config.speed_step), 2))


def render_params(
    source_path: str, output_dir: str, output_stem: str, state: EditState, output_format: object
) -> dict[str, Any]:
    """The engine `render` params that re-render the base file with ``state``."""
    fmt = output_format if output_format in OUTPUT_FORMAT_VALUES else "source"
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "speed", "speed": state.speed}],
        "format": fmt,
    }


def _visible_extension(filename: str) -> str | None:
    suffix = Path(filename.rstrip(_TRAILING_VISIBLE_EXTENSION_CHARS)).suffix
    return suffix[1:].lower() if suffix else None


def output_extension(source_filename: str, output_format: object) -> str:
    """The extension the engine's output policy gives (F-OPS-03); used only for the name length."""
    if output_format in {"mp3", "m4a", "wav", "flac"}:
        return f".{output_format}"
    extension = _visible_extension(source_filename)
    return f".{extension}" if extension in _PRESERVABLE else ".mp3"


def _safe_filename_stem(stem: str) -> str:
    safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in {"-", "_"}) else "_" for ch in stem)
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "audio"


def make_output_stem(
    source_filename: str, output_format: object, *, now: datetime | None = None, token: str | None = None
) -> str:
    """`<ascii-safe-stem>__aqe_<YYYYmmdd_HHMMSS_ffffff>_<8hex>`; with the extension ≤ 120 chars (F-OPS-01)."""
    now = now or datetime.now()
    token = token or os.urandom(4).hex()
    safe_stem = _safe_filename_stem(Path(source_filename).stem or "audio")
    suffix = f"__aqe_{now:%Y%m%d_%H%M%S_%f}_{token}"
    max_stem = max(1, _MAX_NAME - len(suffix) - len(output_extension(source_filename, output_format)))
    return f"{safe_stem[:max_stem]}{suffix}"


def faster_summary(config: SpeedConfig) -> str:
    multiplier = round(float(config.speed_step), 2)
    text = f"x{multiplier:.0f}" if multiplier.is_integer() else f"x{multiplier:g}"
    return f"Increased speed to {text}."
