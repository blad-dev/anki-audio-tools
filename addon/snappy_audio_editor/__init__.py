"""Snappy Audio Editor: quick, non-destructive audio edits in Anki's editor.

This module only registers hooks and imports nothing heavy (SPEC §5.2 rule 1, P8).
Everything else is imported on first use. Without a running Anki (unit tests) it does nothing.
"""

from __future__ import annotations

from typing import Any

try:
    import aqt
except ImportError:  # pure-logic unit tests run without Anki
    aqt = None  # type: ignore[assignment]


def _on_editor_will_load_note(js: str, note: Any, editor: Any) -> str:
    from . import editor as editor_glue

    return editor_glue.on_will_load_note(js, note, editor)


def _on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith("snappy:"):
        return handled
    from . import editor as editor_glue

    return editor_glue.on_js_message(handled, message, context)


def _on_main_window_did_init() -> None:
    from . import runtime

    runtime.on_main_window_did_init()


def _on_profile_will_close() -> None:
    from . import runtime

    runtime.shutdown()


def _register() -> None:
    from aqt import gui_hooks, mw

    assert mw is not None
    mw.addonManager.setWebExports(__name__, r"web/.*\.(js|css)$")
    gui_hooks.editor_will_load_note.append(_on_editor_will_load_note)
    gui_hooks.webview_did_receive_js_message.append(_on_js_message)
    gui_hooks.main_window_did_init.append(_on_main_window_did_init)
    gui_hooks.profile_will_close.append(_on_profile_will_close)


if aqt is not None and getattr(aqt, "mw", None) is not None:
    _register()
