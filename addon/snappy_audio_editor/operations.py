"""Turns an editor operation and the config into an engine job; pure (SPEC §5.2).

Port of the original's AudioEditState speed and volume rules, output naming and status texts.
"""

from __future__ import annotations

import math
import os
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any

from .contracts import EDIT_OP_VALUES, OUTPUT_FORMAT_VALUES
from .records import Record

_PRESERVABLE = frozenset({"mp3", "m4a", "aac", "wav", "flac", "ogg", "oga", "opus", "webm"})
_TRAILING_VISIBLE_EXTENSION_CHARS = ". \t\r\n\v\f"
_MAX_NAME = 120


EDIT_OPS = EDIT_OP_VALUES

# The ranges of the Settings fields and the Speed/Volume popovers (F-TB-16, F-TB-17).
STEP_RANGES: dict[str, tuple[float, float]] = {"speed_step": (1.01, 5.0), "volume_step_db": (1.0, 40.0)}
_STEP_KEY = {
    "slower": "speed_step",
    "faster": "speed_step",
    "volume-down": "volume_step_db",
    "volume-up": "volume_step_db",
}


def clamp_step(key: str, value: object) -> float | None:
    """``value`` clamped to the range of ``key`` and rounded to hundredths; None if it is not a number (F-SPL-03)."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    low, high = STEP_RANGES[key]
    return round(min(high, max(low, float(value))), 2)


class EditConfig(Record):
    """The speed and volume keys of the original's config, with its defaults."""

    __slots__ = ("max_speed", "max_volume_db", "min_speed", "min_volume_db", "speed_step", "volume_step_db")

    def __init__(
        self,
        speed_step: float = 1.5,
        min_speed: float = 0.2,
        max_speed: float = 5.0,
        volume_step_db: float = 15.0,
        min_volume_db: float = -40.0,
        max_volume_db: float = 40.0,
    ) -> None:
        self.speed_step = speed_step
        self.min_speed = min_speed
        self.max_speed = max_speed
        self.volume_step_db = volume_step_db
        self.min_volume_db = min_volume_db
        self.max_volume_db = max_volume_db

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> EditConfig:
        defaults = cls()
        return cls(**{name: float(config.get(name, getattr(defaults, name))) for name in cls.__slots__})

    def with_value(self, op: str, value: object) -> EditConfig:
        """This config with the field's own step for ``op`` (F-SPL-01); a value that is not a number changes nothing."""
        key = _STEP_KEY[op]
        step = clamp_step(key, value)
        if step is None:
            return self
        values = {name: getattr(self, name) for name in self.__slots__}
        values[key] = step
        return EditConfig(**values)


class EditState(Record):
    """The accumulating edit state of an audio file (F-OPS-05): every edit re-renders the base file."""

    __slots__ = ("speed", "volume_db")

    def __init__(self, speed: float = 1.0, volume_db: float = 0.0) -> None:
        self.speed = speed
        self.volume_db = volume_db

    def apply(self, op: str, config: EditConfig) -> EditState:
        """The state after ``op``, rounded to hundredths and clamped as the original did."""
        if op == "faster":
            return EditState(round(min(config.max_speed, self.speed * config.speed_step), 2), self.volume_db)
        if op == "slower":
            return EditState(round(max(config.min_speed, self.speed / config.speed_step), 2), self.volume_db)
        if op == "volume-up":
            return EditState(self.speed, round(min(config.max_volume_db, self.volume_db + config.volume_step_db), 2))
        if op == "volume-down":
            return EditState(self.speed, round(max(config.min_volume_db, self.volume_db - config.volume_step_db), 2))
        raise ValueError(f"Unknown edit operation: {op}")


def render_params(
    source_path: str, output_dir: str, output_stem: str, state: EditState, output_format: object
) -> dict[str, Any]:
    """The engine `render` params that re-render the base file with ``state``."""
    fmt = output_format if output_format in OUTPUT_FORMAT_VALUES else "source"
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "volume", "db": state.volume_db}, {"op": "speed", "speed": state.speed}],
        "format": fmt,
    }


def convert_params(source_path: str, output_dir: str, output_stem: str, target: str) -> dict[str, Any]:
    """The engine `render` params that write the current file in ``target`` format, unchanged (F-OPS-17)."""
    return {"source": source_path, "output_dir": output_dir, "output_stem": output_stem, "steps": [], "format": target}


def format_label(target: str) -> str:
    return "Same as source" if target == "source" else target.upper()


def already_in_format(current_filename: str, target: str) -> str | None:
    """The format label when converting changes nothing: the extension already matches, or the target is
    "Same as source" (the original's is_same_visible_format)."""
    if target == "source" or _visible_extension(current_filename) == target:
        return format_label(target)
    return None


def convert_summary(target: str) -> str:
    return f"Converted audio to {format_label(target)}."


_SHARE_NAME = {"catbox": "Catbox", "litterbox": "Litterbox"}


def share_status(target: str, filename: str, url: str, *, copied: bool) -> str:
    """The status after an upload (F-TB-09): where the link went, or the link itself without a clipboard."""
    if not copied:
        return f"Uploaded {filename}: {url}"
    return f"Copied {_SHARE_NAME[target]} link for {filename}: {url}"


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


def _speed_text(step: float) -> str:
    multiplier = round(float(step), 2)
    return f"x{multiplier:.0f}" if multiplier.is_integer() else f"x{multiplier:g}"


def _db_text(step: float) -> str:
    value = round(float(step), 1)
    return f"{value:.0f} dB" if value.is_integer() else f"{value:.1f} dB"


def operation_summary(op: str, config: EditConfig) -> str:
    """The status line after an edit, naming the configured step like the original (F-STA-01)."""
    return {
        "faster": f"Increased speed to {_speed_text(config.speed_step)}.",
        "slower": f"Decreased speed to {_speed_text(config.speed_step)}.",
        "volume-up": f"Increased volume by {_db_text(config.volume_step_db)}.",
        "volume-down": f"Decreased volume by {_db_text(config.volume_step_db)}.",
    }[op]


def processing_status(argv: list[str], *, show_commands: bool) -> tuple[str, str]:
    """Status text and tooltip while the engine renders; the command only with show_ffmpeg_commands (C5)."""
    if not show_commands:
        return "Processing with ffmpeg", ""
    command = shlex.join(argv)
    return f"Processing with ffmpeg: {command}", command
