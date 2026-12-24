"""Which toolbar buttons show and how, and where the Speed/Volume popovers start; pure (F-TB-01..03, F-SPL).

Config keeps the original's command ids (`aqe:play`), so the original's settings carry over.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, cast

from .contracts import (
    CONVERT_FORMAT_VALUES,
    DENOISE_ALGORITHM_VALUES,
    DPDFNET_ATTN_LIMIT_DB_VALUES,
    GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE,
    GRAPH_RECORDING_CONDITION_VALUES,
    GRAPH_SMOOTHNESS_VALUES,
    GRAPH_VOICE_LOCK_VALUES,
    GRAPH_VOICE_RANGE_VALUES,
    PAUSE_AGGRESSIVENESS_LEVELS,
    PAUSE_AGGRESSIVENESS_VALUES,
    PAUSE_DETECTOR_VALUES,
    PAUSE_SECONDS_RANGE,
    PAUSE_THRESHOLD_DB_RANGE,
    PAUSE_THRESHOLD_RANGE,
    PITCH_HUM_MODE_VALUES,
    RECORDINGS_AFTER_NOTE_VALUES,
    SHARE_TARGET_VALUES,
    SIZE_REDUCTION_BITRATE_KBPS_RANGE,
    SIZE_REDUCTION_CHANNELS_RANGE,
    SIZE_REDUCTION_LEVELS,
    SIZE_REDUCTION_MODE_VALUES,
    SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES,
    TOOLBAR_COMMAND_VALUES,
)
from .operations import (
    SIZE_REDUCTION_CAPS,
    STEP_RANGES,
    EditConfig,
    clamp_step,
)

if TYPE_CHECKING:
    from .contracts import GraphSettings, QuickSettings, ToolbarButton

DEFAULT_VISIBLE_EDITOR_BUTTONS = (
    "aqe:play",
    "aqe:analyze",
    "aqe:chorusing-previous",
    "aqe:chorusing-next",
    "aqe:record-voice",
    "aqe:play-recording",
    "aqe:share-recording",
    "aqe:show-recording-file",
    "aqe:show-file",
    "aqe:share",
    "aqe:copy-file",
    "aqe:preset",
    "aqe:reduce-size",
    "aqe:remove-pauses",
    "aqe:denoise-standard",
    "aqe:slower",
    "aqe:faster",
    "aqe:loudness",
    "aqe:copy-selection",
    "aqe:delete-selection",
    "aqe:delete-rest",
    "aqe:undo",
    "aqe:redo",
    "aqe:settings",
)

_TEXT_BY_DEFAULT = frozenset(
    {"aqe:preset", "aqe:convert", "aqe:reduce-size", "aqe:remove-pauses", "aqe:denoise-standard", "aqe:pitch-hum"}
)
DEFAULT_EDITOR_BUTTON_MODES = {
    command: "text" if command in _TEXT_BY_DEFAULT else "icon"
    for command in (
        "aqe:play",
        "aqe:analyze",
        "aqe:chorusing-previous",
        "aqe:chorusing-next",
        "aqe:record-voice",
        "aqe:play-recording",
        "aqe:share-recording",
        "aqe:show-recording-file",
        "aqe:show-file",
        "aqe:share",
        "aqe:copy-file",
        "aqe:preset",
        "aqe:convert",
        "aqe:reduce-size",
        "aqe:remove-pauses",
        "aqe:denoise-standard",
        "aqe:pitch-hum",
        "aqe:slower",
        "aqe:faster",
        "aqe:copy-selection",
        "aqe:delete-selection",
        "aqe:delete-rest",
        "aqe:volume-down",
        "aqe:volume-up",
        "aqe:loudness",
        "aqe:undo",
        "aqe:redo",
        "aqe:settings",
    )
}
# One panel: any of them shows all four (F-TB-21..24).
RECORDING_BUTTONS = frozenset(
    {"aqe:record-voice", "aqe:play-recording", "aqe:share-recording", "aqe:show-recording-file"}
)
_MODES = frozenset({"text", "icon"})
# The original's ids where they differ; its two marker commands are named the wrong way round (SPEC C2).
_CONFIG_IDS = {
    "graph": "aqe:analyze",
    "denoise": "aqe:denoise-standard",
    "chorusing-back": "aqe:chorusing-next",
    "chorusing-forward": "aqe:chorusing-previous",
}


def config_id(command: str) -> str:
    """The config's id of a button."""
    return _CONFIG_IDS.get(command, f"aqe:{command}")


def toolbar_buttons(config: dict[str, Any]) -> list[ToolbarButton]:
    """The built buttons the config shows, in toolbar order, each with its display mode (F-TB-03).

    A visible list that is not a list means the defaults; an empty one hides every button.
    """
    visible = config.get("visible_editor_buttons")
    if isinstance(visible, list):
        shown = {item for item in visible if isinstance(item, str)}
    else:
        shown = set(DEFAULT_VISIBLE_EDITOR_BUTTONS)
    if shown & RECORDING_BUTTONS:
        shown |= RECORDING_BUTTONS
    modes = config.get("editor_button_modes")
    if not isinstance(modes, dict):
        modes = {}
    buttons: list[ToolbarButton] = []
    for command in TOOLBAR_COMMAND_VALUES:
        key = config_id(command)
        if key in shown:
            mode = modes.get(key)
            mode = mode if mode in _MODES else DEFAULT_EDITOR_BUTTON_MODES[key]
            buttons.append(cast("ToolbarButton", {"command": command, "mode": mode}))
    return buttons


_CHOICES = {
    "output_format": CONVERT_FORMAT_VALUES,
    "share_target": SHARE_TARGET_VALUES,
    "size_reduction_mode": SIZE_REDUCTION_MODE_VALUES,
    "denoise_algorithm": DENOISE_ALGORITHM_VALUES,
    "pause_aggressiveness": PAUSE_AGGRESSIVENESS_VALUES,
    "pitch_hum_mode": PITCH_HUM_MODE_VALUES,
    "pause_detection_algorithm": PAUSE_DETECTOR_VALUES,
    "graph_voice_range": GRAPH_VOICE_RANGE_VALUES,
    "graph_recording_condition": GRAPH_RECORDING_CONDITION_VALUES,
    "graph_smoothness": GRAPH_SMOOTHNESS_VALUES,
    "graph_voice_lock": GRAPH_VOICE_LOCK_VALUES,
}
LIMIT = "dpdfnet_attn_limit_db"
AUTO_ADVANCE = "chorusing_auto_advance_by_default"
COMPARE = "compare_after_recording"
AFTER_NOTE = "recordings_after_note"
# Whole numbers: lowest, highest and default.
_WHOLE = {
    "chorusing_auto_advance_repeats": (1, 20, 3),
    "playback_speed_percent": (50, 100, 100),
    "voice_recording_countdown_seconds": (0, 10, 0),
}
# Whether a detector hears a cleaned clip unless the config says otherwise.
_PREPROCESS = {"pause_silencedetect_preprocess_denoise": True, "pause_silero_preprocess_denoise": False}
DROPOUTS = "graph_connect_short_dropouts_ms"
# The original's graph defaults (config.json, F-GRA-11), by quick-setting key.
GRAPH_DEFAULTS: dict[str, str | int] = {
    "graph_voice_range": "general",
    "graph_recording_condition": "auto",
    "graph_smoothness": "very_smooth",
    "graph_voice_lock": "balanced",
    DROPOUTS: 240,
}


# The range of each Shorten Pauses number, and the digits it is rounded to.
_PAUSE_RANGES: dict[str, tuple[tuple[float, float], int | None]] = {
    "pause_silencedetect_threshold_db": (PAUSE_THRESHOLD_DB_RANGE, None),
    "pause_silencedetect_min_silence_seconds": (PAUSE_SECONDS_RANGE, 3),
    "pause_silencedetect_min_speech_seconds": (PAUSE_SECONDS_RANGE, 3),
    "pause_silero_threshold": (PAUSE_THRESHOLD_RANGE, None),
    "pause_silero_min_silence_seconds": (PAUSE_SECONDS_RANGE, 3),
    "pause_silero_min_speech_seconds": (PAUSE_SECONDS_RANGE, 3),
}


def _cap(key: str, value: object) -> int | None:
    """A Compress cap brought into its setting's range (F-OPS-18): whole numbers only, as the original's."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        return None
    number = int(value)
    if key == "size_reduction_sample_rate_hz":
        return min(SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES, key=lambda rate: (abs(rate - number), rate))
    bitrate = key == "size_reduction_bitrate_kbps"
    low, high = SIZE_REDUCTION_BITRATE_KBPS_RANGE if bitrate else SIZE_REDUCTION_CHANNELS_RANGE
    return max(low, min(high, number))


def quick_value(key: str, value: object) -> float | str | bool | None:
    """A field's quick setting checked for its key: a step clamped to its range (F-SPL-03), or a choice from
    its list; None when it is no value of that setting."""
    choices = _CHOICES.get(key)
    if choices is not None:
        choice = value.strip().lower() if isinstance(value, str) else None
        return choice if choice in choices else None
    if key in SIZE_REDUCTION_CAPS:
        return _cap(key, value)
    if key == LIMIT:
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            return None
        return min(DPDFNET_ATTN_LIMIT_DB_VALUES, key=lambda limit: (abs(limit - value), -limit))
    if key in _PREPROCESS or key in (AUTO_ADVANCE, COMPARE):
        return value if isinstance(value, bool) else None
    if key in _WHOLE:
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            return None
        lowest, highest, _default = _WHOLE[key]
        return max(lowest, min(highest, round(value)))
    if key in _PAUSE_RANGES:
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            return None
        (low, high), digits = _PAUSE_RANGES[key]
        clamped = float(max(low, min(high, value)))
        return clamped if digits is None else round(clamped, digits)
    if key == DROPOUTS:
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            return None
        low, high = GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE
        return max(low, min(high, round(value)))
    return clamp_step(key, value) if key in STEP_RANGES else None


def quick_settings(config: dict[str, Any]) -> QuickSettings:
    """Where each field's split-button popovers start: the config's values, checked (F-SPL-03)."""
    defaults = EditConfig()
    speed = clamp_step("speed_step", config.get("speed_step"))
    volume = clamp_step("volume_step_db", config.get("volume_step_db"))
    output_format = quick_value("output_format", config.get("output_format"))
    settings = {
        "speed_step": defaults.speed_step if speed is None else speed,
        "volume_step_db": defaults.volume_step_db if volume is None else volume,
        "output_format": cast("Any", output_format or "source"),
        "share_target": cast("Any", quick_value("share_target", config.get("share_target")) or "litterbox"),
        **compress_settings(config),
        "denoise_algorithm": quick_value("denoise_algorithm", config.get("denoise_algorithm")) or "standard",
        LIMIT: quick_value(LIMIT, config.get(LIMIT)) or 12,
        **pause_settings(config),
        "pitch_hum_mode": quick_value("pitch_hum_mode", config.get("pitch_hum_mode")) or "direct",
        AUTO_ADVANCE: config.get(AUTO_ADVANCE) is True,
        COMPARE: config.get(COMPARE) is True,
        **_whole_numbers(config),
        **_saved_graph(config),
    }
    return cast("QuickSettings", settings)


def after_note(value: object) -> str:
    """What becomes of the user's recordings on a note they have left (SPEC C30): "ask", "trash" or "keep"."""
    return value if isinstance(value, str) and value in RECORDINGS_AFTER_NOTE_VALUES else "ask"


def _whole_numbers(config: dict[str, Any]) -> dict[str, Any]:
    values = {key: quick_value(key, config.get(key)) for key in _WHOLE}
    return {key: _WHOLE[key][2] if value is None else value for key, value in values.items()}


def pause_settings(config: dict[str, Any]) -> dict[str, Any]:
    """Shorten Pauses' settings; a number without a saved value is its level's own (F-OPS-10)."""
    aggressiveness = str(quick_value("pause_aggressiveness", config.get("pause_aggressiveness")) or "normal")
    detector = quick_value("pause_detection_algorithm", config.get("pause_detection_algorithm")) or "silencedetect"
    settings: dict[str, Any] = {"pause_aggressiveness": aggressiveness, "pause_detection_algorithm": detector}
    for name, default in PAUSE_AGGRESSIVENESS_LEVELS[aggressiveness].items():
        value = quick_value(f"pause_{name}", config.get(f"pause_{name}"))
        settings[f"pause_{name}"] = default if value is None else value
    for key, default in _PREPROCESS.items():
        preprocess = quick_value(key, config.get(key))
        settings[key] = default if preprocess is None else preprocess
    return settings


def _saved_graph(config: dict[str, Any]) -> dict[str, Any]:
    """The graph settings the config holds, a hand-edited value that is none falling back to the original's."""
    values = {key: quick_value(key, config.get(key)) for key in GRAPH_DEFAULTS}
    return {key: default if values[key] is None else values[key] for key, default in GRAPH_DEFAULTS.items()}


def graph_settings(config: dict[str, Any], requested: object) -> GraphSettings:
    """What the engine analyzes with (F-GRA-11): the field's own settings from the page, checked, and the
    saved ones for any that are missing or invalid."""
    saved = _saved_graph(config)
    values = requested if isinstance(requested, dict) else {}
    settings: dict[str, Any] = {}
    for key, fallback in saved.items():
        value = quick_value(key, values.get(key.removeprefix("graph_")))
        settings[key.removeprefix("graph_")] = fallback if value is None else value
    return cast("GraphSettings", settings)


def compress_settings(config: dict[str, Any]) -> dict[str, Any]:
    """The Compress level and caps; a cap without a saved value is the level's own (F-OPS-18)."""
    mode = str(quick_value("size_reduction_mode", config.get("size_reduction_mode")) or "normal")
    settings: dict[str, Any] = {"size_reduction_mode": mode}
    level = SIZE_REDUCTION_LEVELS[mode]
    for key in SIZE_REDUCTION_CAPS:
        cap = _cap(key, config.get(key))
        settings[key] = level[key.removeprefix("size_reduction_")] if cap is None else cap
    return settings
