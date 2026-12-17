"""Note load, pure: which fields get controls and the bootstrap that mounts them (SPEC §5.3, §5.5).

No engine call and no disk I/O happen here; the scan takes microseconds per field.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from .errors import UnsupportedAudioError
from .sound_refs import select_first_sound_reference

if TYPE_CHECKING:
    from .contracts import MountField


def audio_fields(fields: Sequence[str]) -> list[MountField]:
    """Fields whose first sound reference is supported (F-FLD-01, F-FLD-02)."""
    found: list[MountField] = []
    for ord_, html in enumerate(fields):
        try:
            selection = select_first_sound_reference(html)
        except UnsupportedAudioError:
            continue
        if selection.selected is not None:
            found.append({"ord": ord_, "filename": selection.selected.filename})
    return found


def _json(data: Any) -> str:
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def bootstrap_js(data: dict[str, Any], script_url: str) -> str:
    """Mount ``data`` now, or queue it and load editor-core.js once per page."""
    if not data["fields"]:
        return f"window.__snappy&&__snappy.mount({_json(data)});"
    return (
        "(function(d){var w=window;if(w.__snappy){w.__snappy.mount(d);return}"
        "(w.__snappyQ=w.__snappyQ||[]).push(d);if(w.__snappyL)return;w.__snappyL=1;"
        "var s=document.createElement('script');s.src=" + json.dumps(script_url) + ";document.head.appendChild(s)})"
        f"({_json(data)});"
    )
