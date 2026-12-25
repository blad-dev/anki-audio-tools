"""Note load, pure: which fields get controls and the bootstrap that mounts them (SPEC §5.3, §5.5).

No engine call and no disk I/O happen here; the scan takes microseconds per field.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from .sound_refs import supported_sound_references

if TYPE_CHECKING:
    from .contracts import MountField, PlaySettings

PLAY_KEYS = ("repeat_playback_by_default", "repeat_pause_seconds")
MAX_REPEAT_PAUSE_SECONDS = 10.0


def audio_fields(fields: Sequence[str]) -> list[MountField]:
    """Fields with a supported sound reference, with all their supported files (F-FLD-01, F-FLD-02, SPEC C8)."""
    found: list[MountField] = []
    for ord_, html in enumerate(fields):
        files = [ref.filename for ref in supported_sound_references(html)]
        if files:
            found.append({"ord": ord_, "files": files})
    return found


def play_value(key: str, value: object) -> bool | float | None:
    """A Play popover setting checked for its key, the pause brought into its range; None when it is no value of it."""
    if key == "repeat_playback_by_default":
        return value if isinstance(value, bool) else None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return max(0.0, min(MAX_REPEAT_PAUSE_SECONDS, round(float(value), 1)))


def play_settings(config: dict[str, Any]) -> PlaySettings:
    """Each field's Play popover starts from these (F-PLY-02, F-TB-06); only its save button changes them."""
    pause = play_value("repeat_pause_seconds", config.get("repeat_pause_seconds"))
    return {"repeat": config.get("repeat_playback_by_default") is True, "pause": 0.0 if pause is None else pause}


def marker_settings(config: dict[str, Any]) -> dict[str, Any]:
    """The graph's markers: auto-advance needs them without a button too (F-CHO-01, F-CHO-04, F-GRA-07)."""
    shift = bool(config.get("selection_marker_shift_buttons_enabled", False))
    return {"markers": marker_interval(config), **({"shift": True} if shift else {})}


def marker_interval(config: dict[str, Any]) -> int:
    """How far apart the graph's markers start, in ms."""
    interval = config.get("chorusing_marker_interval_ms")
    if isinstance(interval, bool) or not isinstance(interval, int | float) or not math.isfinite(interval):
        interval = 500
    return max(50, min(10_000, round(interval)))


def _json(data: Any) -> str:
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


# Once per page: our scripts' uncaught errors go into the log (F-RUN-02); Anki's and other add-ons' are not ours. Nor is
# an AbortError: Anki's new editor, whose loadNote we wrap, stops loading a note that way when the next one comes.
_WATCH = (
    "window.__snappyW||(window.__snappyW=1,(function(w){function f(t,s){/\\/web\\/editor-/.test(s)&&"
    "pycmd('snappy:'+JSON.stringify({cmd:'page-error',text:String(t),stack:s}))}"
    "w.addEventListener('error',function(e){f(e.message,e.error&&e.error.stack||e.filename)});"
    "w.addEventListener('unhandledrejection',function(e){var r=e.reason||{};"
    "r.name==='AbortError'||f(e.reason,r.stack)})})(window));"
)


def settings_js(config: dict[str, Any]) -> str:
    """Give the page new settings for the note it shows, or for the one that waits for editor-core.js."""
    return (
        f"window.__snappyC={_json(config)};window.__snappy?__snappy.adopt(__snappyC):"
        "window.__snappyQ=(window.__snappyQ||[]).map(d=>Object.assign({},__snappyC,{note:d.note,fields:d.fields}));"
    )


# The note that the page shows was loaded once more: its toolbars stay as they are.
AGAIN_JS = "window.__snappy&&__snappy.again();"
HEAR_JS = "window.__snappy&&__snappy.hear();"


def bootstrap_js(data: dict[str, Any], script_url: str, config: dict[str, Any] | None = None) -> str:
    """Mount ``data`` now, or queue it and load editor-core.js once per page.

    ``config`` (play, toolbar, quick settings) is stored on the page only when given, so a switch sends just
    this note's fields: the page keeps every distinct script it ran, literals included (SPEC §5.3, P9).
    """
    keep = f"window.__snappyC={_json(config)};{_WATCH}" if config is not None else ""
    if not data["fields"]:
        # While editor-core.js loads, the note before still waits for it and must not appear now.
        mount = f"__snappy.mount(Object.assign({{}},window.__snappyC,{_json(data)}))"
        return f"{keep}window.__snappy?{mount}:window.__snappyQ=[];"
    return (
        keep + "(function(d){var w=window;d=Object.assign({},w.__snappyC,d);if(w.__snappy){w.__snappy.mount(d);return}"
        "(w.__snappyQ=w.__snappyQ||[]).push(d);if(w.__snappyL)return;w.__snappyL=1;"
        "var s=document.createElement('script');s.src=" + json.dumps(script_url) + ";document.head.appendChild(s)})"
        f"({_json(data)});"
    )
