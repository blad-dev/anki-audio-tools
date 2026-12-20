"""Note load, pure: which fields get controls and the bootstrap that mounts them (SPEC §5.3, §5.5).

No engine call and no disk I/O happen here; the scan takes microseconds per field.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from .sound_refs import supported_sound_references

if TYPE_CHECKING:
    from .contracts import MountField, PlaySettings

MAX_REPEAT_PAUSE_SECONDS = 10.0


def audio_fields(fields: Sequence[str]) -> list[MountField]:
    """Fields with a supported sound reference, with all their supported files (F-FLD-01, F-FLD-02, SPEC C8)."""
    found: list[MountField] = []
    for ord_, html in enumerate(fields):
        files = [ref.filename for ref in supported_sound_references(html)]
        if files:
            found.append({"ord": ord_, "files": files})
    return found


def play_settings(config: dict[str, Any]) -> PlaySettings:
    """Each field's Play menu starts from these (F-PLY-02, F-TB-06); changing them there doesn't change config."""
    pause = config.get("repeat_pause_seconds")
    if isinstance(pause, bool) or not isinstance(pause, int | float):
        pause = 0.0
    return {
        "repeat": bool(config.get("repeat_playback_by_default", True)),
        "pause": max(0.0, min(MAX_REPEAT_PAUSE_SECONDS, round(float(pause), 1))),
    }


def _json(data: Any) -> str:
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def bootstrap_js(data: dict[str, Any], script_url: str, config: dict[str, Any] | None = None) -> str:
    """Mount ``data`` now, or queue it and load editor-core.js once per page.

    ``config`` (play, toolbar, quick settings) is stored on the page only when given, so a switch sends just
    this note's fields: the page keeps every distinct script it ran, literals included (SPEC §5.3, P9).
    """
    keep = f"window.__snappyC={_json(config)};" if config is not None else ""
    if not data["fields"]:
        return f"{keep}window.__snappy&&__snappy.mount(Object.assign({{}},window.__snappyC,{_json(data)}));"
    return (
        keep + "(function(d){var w=window;d=Object.assign({},w.__snappyC,d);if(w.__snappy){w.__snappy.mount(d);return}"
        "(w.__snappyQ=w.__snappyQ||[]).push(d);if(w.__snappyL)return;w.__snappyL=1;"
        "var s=document.createElement('script');s.src=" + json.dumps(script_url) + ";document.head.appendChild(s)})"
        f"({_json(data)});"
    )
