"""Snappy Audio Editor: quick, non-destructive audio edits in Anki's editor.

This module only registers hooks and imports nothing heavy (SPEC §5.2 rule 1, P8).
Everything else is imported on first use. Without a running Anki (unit tests) it does nothing.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from typing import Any

IMPORT_STARTED = time.perf_counter()
TEST_MODE = os.environ.get("SNAPPY_TEST_MODE") == "1"
# Main-thread work of the add-on in test mode, for P7 and P8:
# (name, wall ms, of that in Python's garbage collector, thread CPU ms).
MAIN_THREAD_WORK: list[tuple[str, float, float, float]] = []
_GC_MS = [0.0, 0.0]  # total collector time, start of the running collection


def _on_gc(phase: str, _info: dict[str, int]) -> None:
    if phase == "start":
        _GC_MS[1] = time.perf_counter()
    else:
        _GC_MS[0] += (time.perf_counter() - _GC_MS[1]) * 1000


def record_work(name: str, started: float, gc_started: float, cpu_started: float) -> None:
    MAIN_THREAD_WORK.append(
        (
            name,
            (time.perf_counter() - started) * 1000,
            _GC_MS[0] - gc_started,
            (time.thread_time() - cpu_started) * 1000,
        )
    )


if TEST_MODE:
    import gc

    gc.callbacks.append(_on_gc)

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


def _on_editor_field_changed(note: Any) -> None:
    from . import editor as editor_glue

    editor_glue.on_field_changed_by_user(note)


def _on_editor_did_unfocus_field(changed: bool, note: Any, _ord: int) -> bool:
    _on_editor_field_changed(note)
    return changed


def _on_browser_menus_did_init(browser: Any) -> None:
    from . import browser_menu

    browser_menu.add_actions(browser)


def _on_note_added(note: Any) -> None:
    from . import trigger_hooks

    trigger_hooks.on_note_added(note)


def _on_operation(changes: Any, initiator: Any) -> None:
    if initiator is not None and changes.note_text:
        from . import trigger_hooks

        trigger_hooks.on_operation(initiator)


def _on_main_window_did_init() -> None:
    from . import runtime

    runtime.on_main_window_did_init()


def _on_profile_will_close() -> None:
    from . import runtime

    runtime.shutdown()


def _guarded(fn: Callable[..., Any], fallback: Callable[..., Any]) -> Callable[..., Any]:
    """``fn`` for a hook of Anki's, which would remove one that raises: a single error would then disable the add-on
    until Anki restarts. The error is logged, and Anki gets what ``fallback`` makes of the same arguments."""

    def guarded(*args: Any) -> Any:
        try:
            return fn(*args)
        except Exception:
            logging.getLogger(__name__).exception("%s failed", fn.__name__)
            return fallback(*args)

    return guarded


def _timed(name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    """In test mode, record how long a hook runs, lazy imports included."""
    if not TEST_MODE:
        return fn

    def timed(*args: Any) -> Any:
        started, gc_started, cpu_started = time.perf_counter(), _GC_MS[0], time.thread_time()
        try:
            return fn(*args)
        finally:
            record_work(name, started, gc_started, cpu_started)

    return timed


def _register() -> None:
    from aqt import gui_hooks, mw

    assert mw is not None
    mw.addonManager.setWebExports(__name__, r"web/.*\.(js|css)$")
    hooks = (
        (gui_hooks.editor_will_load_note, "editor_will_load_note", _on_editor_will_load_note, lambda js, *_: js),
        (gui_hooks.webview_did_receive_js_message, "bridge", _on_js_message, lambda *_: (True, None)),
        (gui_hooks.editor_did_fire_typing_timer, "editor_typing", _on_editor_field_changed, lambda *_: None),
        (gui_hooks.add_cards_did_add_note, "note_added", _on_note_added, lambda *_: None),
        (gui_hooks.operation_did_execute, "operation", _on_operation, lambda *_: None),
        (gui_hooks.browser_menus_did_init, "browser_menus", _on_browser_menus_did_init, lambda *_: None),
        (
            gui_hooks.editor_did_unfocus_field,
            "editor_unfocus",
            _on_editor_did_unfocus_field,
            lambda changed, *_: changed,
        ),
    )
    for hook, name, fn, fallback in hooks:
        hook.append(_timed(name, _guarded(fn, fallback)))
    gui_hooks.main_window_did_init.append(_timed("main_window_did_init", _on_main_window_did_init))
    gui_hooks.profile_will_close.append(_on_profile_will_close)


if aqt is not None and getattr(aqt, "mw", None) is not None:
    _register()
if TEST_MODE:
    MAIN_THREAD_WORK.append(("import", (time.perf_counter() - IMPORT_STARTED) * 1000, 0.0, 0.0))
