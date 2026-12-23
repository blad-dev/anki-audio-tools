"""Turns an editor operation and the config into an engine job; pure (SPEC §5.2).

Port of the original's AudioEditState speed and volume rules, output naming and status texts.
"""

from __future__ import annotations

import math
import os
import shlex
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .contracts import EDIT_OP_VALUES, OUTPUT_FORMAT_VALUES
from .l10n import tr
from .records import Record

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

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

    __slots__ = ("pauses", "speed", "volume_db")

    def __init__(
        self, speed: float = 1.0, volume_db: float = 0.0, pauses: tuple[tuple[str, Any], ...] | None = None
    ) -> None:
        self.speed = speed
        self.volume_db = volume_db
        self.pauses = pauses  # the settings the pauses are cut with, the saved ones for those it lacks; None: not cut

    def apply(self, op: str, config: EditConfig) -> EditState:
        """The state after ``op``, rounded to hundredths and clamped as the original did."""
        speed, volume_db = self.speed, self.volume_db
        if op == "faster":
            speed = round(min(config.max_speed, speed * config.speed_step), 2)
        elif op == "slower":
            speed = round(max(config.min_speed, speed / config.speed_step), 2)
        elif op == "volume-up":
            volume_db = round(min(config.max_volume_db, volume_db + config.volume_step_db), 2)
        elif op == "volume-down":
            volume_db = round(max(config.min_volume_db, volume_db - config.volume_step_db), 2)
        else:
            raise ValueError(f"Unknown edit operation: {op}")
        return EditState(speed, volume_db, self.pauses)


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
    return tr("Same as source") if target == "source" else target.upper()


def already_in_format(current_filename: str, target: str) -> str | None:
    """The format label when converting changes nothing: the extension already matches, or the target is
    "Same as source" (the original's is_same_visible_format)."""
    if target == "source" or _visible_extension(current_filename) == target:
        return format_label(target)
    return None


def convert_summary(target: str) -> str:
    return tr("Converted audio to {0}.", format_label(target))


# Compress Audio (F-TB-12, F-OPS-18): the caps' config keys; each level's own caps (where its popover starts),
# the ranges and the sample rates come from contracts/common.schema.json.
SIZE_REDUCTION_CAPS = ("size_reduction_bitrate_kbps", "size_reduction_sample_rate_hz", "size_reduction_channels")


def compress_params(source_path: str, output_dir: str, output_stem: str, caps: Mapping[str, Any]) -> dict[str, Any]:
    """The engine `render` params that compress the current file to MP3 with a field's level and caps."""
    step = {
        "op": "compress",
        "mode": caps["size_reduction_mode"],
        "bitrate_kbps": caps["size_reduction_bitrate_kbps"],
        "sample_rate_hz": caps["size_reduction_sample_rate_hz"],
        "channels": caps["size_reduction_channels"],
    }
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [step],
        "format": "mp3",
    }


def compress_summary(mode: str) -> str:
    return tr("Compressed audio with {0} level.", LEVELS[mode])


def region_params(
    source_path: str,
    output_dir: str,
    output_stem: str,
    start_ms: int,
    end_ms: int,
    output_format: object = "source",
    *,
    keep: bool,
) -> dict[str, Any]:
    """The engine `render` params that cut a region out of the current file, or everything else (F-OPS-21)."""
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "region", "start_ms": start_ms, "end_ms": end_ms, "keep": keep}],
        "format": output_format if output_format in OUTPUT_FORMAT_VALUES else "source",
    }


def region_summary(start_ms: int, end_ms: int, *, keep: bool, beside: bool = False) -> str:
    part = f"{start_ms}-{end_ms} ms"
    if beside:
        return tr("Copied selection {0} into a new file.", part)
    return tr("Kept only selection {0}.", part) if keep else tr("Deleted selection {0}.", part)


DENOISE_LABELS = {
    "standard": tr("Standard"),
    "rnnoise": tr("RNNoise"),
    "dpdfnet": tr("DPDFNet"),
    "voice_only": tr("Spleeter"),
}
LEVELS = {"gentle": tr("Gentle"), "normal": tr("Normal"), "aggressive": tr("Aggressive")}
DPDFNET_LEVELS = {6: LEVELS["gentle"], 12: LEVELS["normal"], 18: LEVELS["aggressive"]}


def denoise_params(
    source_path: str,
    output_dir: str,
    output_stem: str,
    algorithm: str,
    output_format: object,
    *,
    post_filter: bool,
    limit_db: int,
) -> dict[str, Any]:
    """The engine `render` params that remove noise from the current file (F-OPS-12, F-OPS-13, F-OPS-14, F-OPS-15)."""
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "denoise", "algorithm": algorithm, "post_filter": post_filter, "limit_db": limit_db}],
        "format": output_format if output_format in OUTPUT_FORMAT_VALUES else "source",
    }


def denoise_label(algorithm: str) -> str:
    """What the status says while it runs."""
    if algorithm == "voice_only":
        return tr("Separating vocals with Spleeter")
    return tr("Denoising with {0}", DENOISE_LABELS[algorithm])


def denoise_summary(algorithm: str, limit_db: int) -> str:
    label = DENOISE_LABELS[algorithm]
    if algorithm == "dpdfnet":
        return tr("Cleaned audio with {0} at {1} aggressiveness.", label, DPDFNET_LEVELS[limit_db])
    return tr("Cleaned audio with {0}.", label)


def loudness_params(source_path: str, output_dir: str, output_stem: str, output_format: object) -> dict[str, Any]:
    """The engine `render` params that make a file as loud as every other one (SPEC C17)."""
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "loudness"}],
        "format": output_format if output_format in OUTPUT_FORMAT_VALUES else "source",
    }


PITCH_HUM_LABELS = {"direct": tr("Pitch-to-hum"), "pitch_tier": tr("PitchTier")}


def pitch_hum_params(
    source_path: str, output_dir: str, output_stem: str, mode: str, graph: Mapping[str, object], output_format: object
) -> dict[str, Any]:
    """The engine `render` params that hum the current file with the saved graph settings (F-OPS-19, F-OPS-20)."""
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [{"op": "pitch_hum", "mode": mode, "settings": dict(graph)}],
        "format": output_format if output_format in OUTPUT_FORMAT_VALUES else "source",
    }


def pitch_hum_summary(mode: str) -> str:
    return tr("Rendered pitch hum with {0} mode.", PITCH_HUM_LABELS[mode])


# Each detector's settings, by RemovePausesCommand's fields (F-TB-13).
PAUSE_KEYS: dict[str, dict[str, str]] = {
    "silencedetect": {
        "threshold": "pause_silencedetect_threshold_db",
        "min_silence_seconds": "pause_silencedetect_min_silence_seconds",
        "min_speech_seconds": "pause_silencedetect_min_speech_seconds",
        "preprocess_denoise": "pause_silencedetect_preprocess_denoise",
    },
    "silero_vad": {
        "threshold": "pause_silero_threshold",
        "min_silence_seconds": "pause_silero_min_silence_seconds",
        "min_speech_seconds": "pause_silero_min_speech_seconds",
        "preprocess_denoise": "pause_silero_preprocess_denoise",
    },
}


def shorten_pauses_params(
    source_path: str,
    output_dir: str,
    output_stem: str,
    pauses: Mapping[str, Any],
    config: Mapping[str, Any],
    artifact_dir: str,
    created_at: datetime,
    *,
    limit_db: int,
) -> dict[str, Any]:
    """The engine `render` params that cut the pauses out of a file (F-OPS-10); ``artifact_dir`` keeps every stage and
    the settings it ran with (F-OPS-11)."""
    output_format = config.get("output_format", "source")
    snapshot = {
        "ffmpeg_path": "",  # the engine links FFmpeg in
        "deep_filter_post_filter": bool(config.get("deep_filter_post_filter", True)),
        **pauses,
        "speed": {"min": config.get("min_speed", 0.2), "max": config.get("max_speed", 5.0)},
        "output_format": output_format,
    }
    detector = pauses["pause_detection_algorithm"]
    step = {
        "op": "shorten_pauses",
        "detector": detector,
        "aggressiveness": pauses["pause_aggressiveness"],
        **{field: pauses[key] for field, key in PAUSE_KEYS[detector].items()},
        "limit_db": limit_db,
        "artifacts": {
            "dir": artifact_dir,
            "created_at": created_at.astimezone(UTC).isoformat(),
            "config": snapshot,
        },
    }
    return {
        "source": source_path,
        "output_dir": output_dir,
        "output_stem": output_stem,
        "steps": [step],
        "format": output_format if output_format in OUTPUT_FORMAT_VALUES else "source",
    }


def shorten_pauses_summary(level: str) -> str:
    return tr("Shortened pauses with {0} level.", LEVELS[level])


def source_info_text(bit_rate: int | None, sample_rate: int | None, channels: int | None, size: int) -> str:
    """The Compress popover's line about the current file, as the original's formatSourceMetadata wrote it."""

    def known(value: int | None, text: Callable[[int], str]) -> str:
        return text(value) if value is not None and value > 0 else tr("unknown")

    return tr(
        "Current: {0}, {1}, channels {2}, size {3}",
        known(bit_rate, lambda rate: f"{max(1, _js_round(rate / 1000))} kbps"),
        known(sample_rate, lambda rate: f"{rate} Hz"),
        known(channels, str),
        known(size, _file_size),
    )


def _js_round(value: float) -> int:
    return math.floor(value + 0.5)


def _file_size(size: int) -> str:
    units = ("bytes", "KB", "MB", "GB", "TB")
    scaled, unit = float(size), 0
    while scaled >= 1024 and unit < len(units) - 1:
        scaled /= 1024
        unit += 1
    compact = f"{scaled:.1f}".removesuffix(".0")
    return f"{compact} {units[unit]} ({size:,} bytes)"


_SHARE_NAME = {"catbox": "Catbox", "litterbox": "Litterbox"}


def share_status(target: str, filename: str, url: str, *, copied: bool) -> str:
    """The status after an upload (F-TB-09): where the link went, or the link itself without a clipboard."""
    if not copied:
        return tr("Uploaded {0}: {1}", filename, url)
    return tr("Copied {0} link for {1}: {2}", _SHARE_NAME[target], filename, url)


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
    safe_stem = _safe_filename_stem(Path(source_filename).stem)
    suffix = f"__aqe_{now:%Y%m%d_%H%M%S_%f}_{token}"
    max_stem = max(1, _MAX_NAME - len(suffix) - len(output_extension(source_filename, output_format)))
    return f"{safe_stem[:max_stem]}{suffix}"


def make_visualization_stem(source_filename: str, now: datetime) -> str:
    """The graph image's name, without its .svg (F-BAT-04)."""
    suffix = f"__aqe_viz_{now:%Y%m%d_%H%M%S_%f}"
    stem = _safe_filename_stem(Path(source_filename).stem)
    return f"{stem[: max(1, _MAX_NAME - len(suffix) - len('.svg'))]}{suffix}"


def _speed_text(step: float) -> str:
    return f"x{round(float(step), 2):g}"


def _db_text(step: float) -> str:
    value = round(float(step), 1)
    return f"{value:.0f} dB" if value.is_integer() else f"{value:.1f} dB"


def operation_summary(op: str, config: EditConfig) -> str:
    """The status line after an edit, naming the configured step like the original (F-STA-01)."""
    return {
        "faster": tr("Increased speed to {0}.", _speed_text(config.speed_step)),
        "slower": tr("Decreased speed to {0}.", _speed_text(config.speed_step)),
        "volume-up": tr("Increased volume by {0}.", _db_text(config.volume_step_db)),
        "volume-down": tr("Decreased volume by {0}.", _db_text(config.volume_step_db)),
    }[op]


def processing_status(argv: list[str], label: str, *, show_commands: bool) -> tuple[str, str]:
    """Status text and tooltip while the engine does what ``label`` says; the command only with
    show_ffmpeg_commands (C5)."""
    if not show_commands:
        return label, ""
    command = shlex.join(argv)
    return f"{label}: {command}", command
