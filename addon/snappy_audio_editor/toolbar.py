"""Which toolbar buttons show and how, and where the Speed/Volume popovers start; pure (F-TB-01..03, F-SPL).

Config keeps the original's command ids (`aqe:play`), so the original's settings carry over.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from .contracts import TOOLBAR_COMMAND_VALUES
from .operations import EditConfig, clamp_step

if TYPE_CHECKING:
    from .contracts import QuickSettings, ToolbarButton

DEFAULT_VISIBLE_EDITOR_BUTTONS = (
    "aqe:play",
    "aqe:analyze",
    "aqe:chorusing-previous",
    "aqe:chorusing-next",
    "aqe:show-file",
    "aqe:share",
    "aqe:preset",
    "aqe:reduce-size",
    "aqe:remove-pauses",
    "aqe:denoise-standard",
    "aqe:slower",
    "aqe:faster",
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
        "aqe:preset",
        "aqe:convert",
        "aqe:reduce-size",
        "aqe:remove-pauses",
        "aqe:denoise-standard",
        "aqe:pitch-hum",
        "aqe:slower",
        "aqe:faster",
        "aqe:delete-selection",
        "aqe:delete-rest",
        "aqe:volume-down",
        "aqe:volume-up",
        "aqe:undo",
        "aqe:redo",
        "aqe:settings",
    )
}
_MODES = frozenset({"text", "icon"})


def toolbar_buttons(config: dict[str, Any]) -> list[ToolbarButton]:
    """The built buttons the config shows, in toolbar order, each with its display mode (F-TB-03).

    A visible list that is not a list means the defaults; an empty one hides every button.
    """
    visible = config.get("visible_editor_buttons")
    if isinstance(visible, list):
        shown = {item for item in visible if isinstance(item, str)}
    else:
        shown = set(DEFAULT_VISIBLE_EDITOR_BUTTONS)
    modes = config.get("editor_button_modes")
    if not isinstance(modes, dict):
        modes = {}
    buttons: list[ToolbarButton] = []
    for command in TOOLBAR_COMMAND_VALUES:
        key = f"aqe:{command}"
        if key in shown:
            mode = modes.get(key)
            mode = mode if mode in _MODES else DEFAULT_EDITOR_BUTTON_MODES[key]
            buttons.append(cast("ToolbarButton", {"command": command, "mode": mode}))
    return buttons


def quick_settings(config: dict[str, Any]) -> QuickSettings:
    """Where each field's Speed and Volume popovers start: the config's steps, clamped (F-SPL-03)."""
    defaults = EditConfig()
    speed = clamp_step("speed_step", config.get("speed_step"))
    volume = clamp_step("volume_step_db", config.get("volume_step_db"))
    return {
        "speed_step": defaults.speed_step if speed is None else speed,
        "volume_step_db": defaults.volume_step_db if volume is None else volume,
    }
