"""The Settings window's config: what it shows and what it may save (F-SET); pure."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, cast

from .batch import WARN
from .contracts import TOOLBAR_COMMAND_VALUES
from .editor_mount import PLAY_KEYS, marker_interval, play_settings, play_value
from .engine_client import FILES_AT_ONCE, files_at_once
from .field_session import normalize_history_size
from .l10n import SETTING as LANGUAGE
from .l10n import chosen_language, tr
from .presets import KEY as PRESETS
from .presets import read_presets
from .recording import PATIENCE, REMIND
from .shortcuts import KEY as SHORTCUTS
from .shortcuts import chosen_shortcuts
from .text_size import KEY as SIZE
from .text_size import size_percent
from .toolbar import (
    AFTER_NOTE,
    DEFAULT_EDITOR_BUTTON_MODES,
    DEFAULT_VISIBLE_EDITOR_BUTTONS,
    after_note,
    config_id,
    quick_settings,
    quick_value,
)
from .triggers import KEY as RULES
from .triggers import check_rules

if TYPE_CHECKING:
    from .contracts import SettingsConfig

INVALID = "Invalid settings payload"
_SWITCHES = {
    "deep_filter_post_filter": True,
    "show_graph_by_default": True,
    "play_on_open": True,
    "selection_marker_shift_buttons_enabled": False,
    "enable_reviewer_editor": False,
    "debug_logging": True,
    "show_ffmpeg_commands": False,
    REMIND: True,
    WARN: True,
}
# Lowest, highest and default.
_LIMITS = {
    "min_speed": (0.2, 5.0, 0.2),
    "max_speed": (0.2, 5.0, 5.0),
    "min_volume_db": (-40.0, 40.0, -40.0),
    "max_volume_db": (-40.0, 40.0, 40.0),
    **PATIENCE,
}
BUTTONS, MODES = "visible_editor_buttons", "editor_button_modes"
_BUTTON_IDS = [config_id(command) for command in TOOLBAR_COMMAND_VALUES]


def settings_config(config: dict[str, Any]) -> SettingsConfig:
    """Every setting, a missing or unusable one with its default. Presets and rules that are none are left out."""
    shown: dict[str, Any] = {**quick_settings(config)}
    play = play_settings(config)
    shown.update(zip(PLAY_KEYS, (play["repeat"], play["pause"]), strict=True))
    for key, default in _SWITCHES.items():
        value = config.get(key)
        shown[key] = value if isinstance(value, bool) else default
    for key, (_low, _high, default) in _LIMITS.items():
        number = _value(key, config.get(key))
        shown[key] = default if number is None else number
    shown["chorusing_marker_interval_ms"] = marker_interval(config)
    shown["editor_history_size"] = normalize_history_size(config.get("editor_history_size"))
    shown[FILES_AT_ONCE] = files_at_once(config.get(FILES_AT_ONCE)) or 0
    shown[LANGUAGE] = chosen_language(config) or ""
    shown[SIZE] = size_percent(config)
    shown[AFTER_NOTE] = after_note(config.get(AFTER_NOTE))
    shown[SHORTCUTS] = chosen_shortcuts(config.get(SHORTCUTS)) or {}
    buttons = _value(BUTTONS, config.get(BUTTONS))
    shown[BUTTONS] = _value(BUTTONS, list(DEFAULT_VISIBLE_EDITOR_BUTTONS)) if buttons is None else buttons
    modes = config.get(MODES)
    chosen = modes if isinstance(modes, dict) else {}
    shown[MODES] = {**DEFAULT_EDITOR_BUTTON_MODES, **{key: mode for key, mode in chosen.items() if _is_mode(key, mode)}}
    shown[PRESETS] = [preset for preset in _items(config, PRESETS) if _is_preset(preset)]
    shown[RULES] = [rule for rule in map(_rule_shape, _items(config, RULES)) if rule is not None]
    return cast("SettingsConfig", shown)


def checked(raw: object) -> dict[str, Any]:
    """The settings the window sent, each brought into its range. ValueError, for the user, when one is no value of
    its setting, or a preset or a rule is not complete."""
    if not isinstance(raw, dict) or raw.keys() != settings_config({}).keys():
        raise ValueError(INVALID)
    config = {key: value if key in (PRESETS, RULES) else _value(key, value) for key, value in raw.items()}
    for key, value in config.items():
        if value is None or (key in (PRESETS, RULES) and not isinstance(value, list)):
            raise ValueError(f"{INVALID}: {key}")
    if config["min_speed"] > config["max_speed"]:
        raise ValueError(tr("The minimum speed must not be above the maximum speed."))
    if config["min_volume_db"] > config["max_volume_db"]:
        raise ValueError(tr("The minimum volume must not be above the maximum volume."))
    read_presets(config)
    check_rules(config)
    return config


def changes(shown: SettingsConfig | dict[str, Any], sent: dict[str, Any]) -> dict[str, Any]:
    """What the user changed: a setting that was saved elsewhere meanwhile, as by a popover, keeps its value."""
    return {key: value for key, value in sent.items() if value != dict(shown)[key]}


def _value(key: str, value: object) -> Any:
    """``value`` brought into the range of ``key``; None when it is no value of that setting."""
    if key in PLAY_KEYS:
        return play_value(key, value)
    if key in _SWITCHES:
        return value if isinstance(value, bool) else None
    if key == FILES_AT_ONCE:
        return files_at_once(value)
    if key == SIZE:
        return value if size_percent({SIZE: value}) == value else None
    if key == AFTER_NOTE:
        return value if after_note(value) == value else None
    if key == SHORTCUTS:
        return chosen_shortcuts(value)
    if key == LANGUAGE:
        return value if value == "" else chosen_language({LANGUAGE: value})
    if key == BUTTONS:
        return [button for button in _BUTTON_IDS if button in value] if isinstance(value, list) else None
    if key == MODES:
        return value if isinstance(value, dict) and all(_is_mode(*item) for item in value.items()) else None
    if key not in _LIMITS and key not in ("chorusing_marker_interval_ms", "editor_history_size"):
        return quick_value(key, value)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    if key == "chorusing_marker_interval_ms":
        return marker_interval({key: value})
    if key == "editor_history_size":
        return normalize_history_size(value)
    low, high, _default = _LIMITS[key]
    return round(min(high, max(low, float(value))), 2)


def _is_mode(key: object, mode: object) -> bool:
    return key in DEFAULT_EDITOR_BUTTON_MODES and mode in ("text", "icon")


def _items(config: dict[str, Any], key: str) -> list[Any]:
    value = config.get(key)
    return value if isinstance(value, list) else []


def _is_preset(raw: object) -> bool:
    try:
        read_presets({PRESETS: [raw]})
    except ValueError:
        return False
    return True


def _rule_shape(raw: object) -> dict[str, Any] | None:
    """A rule as the window edits it, whether it can run or not; None when it is none."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not isinstance(raw.get("note_type"), dict):
        return None
    if raw.get("event") not in ("add", "edit") or raw.get("action_type") not in ("operation", "preset"):
        return None
    type_id, parameters = raw["note_type"].get("id"), raw.get("parameters")
    return {
        "id": raw["id"],
        "name": str(raw.get("name") or ""),
        "enabled": raw.get("enabled") is True,
        "event": raw["event"],
        "note_type": {"id": type_id if type(type_id) is int else None, "name": str(raw["note_type"].get("name") or "")},
        "source_field": str(raw.get("source_field") or ""),
        "action_type": raw["action_type"],
        **{key: str(raw[key]) if raw.get(key) else None for key in ("operation", "preset_id", "target_field")},
        "parameters": parameters if isinstance(parameters, dict) else {},
    }
