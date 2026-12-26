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


def _on_editor_did_init(editor: Any) -> None:
    from . import new_editor

    new_editor.on_editor_did_init(editor)


def _on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith("snappy:"):
        return handled
    from . import editor as editor_glue

    return editor_glue.on_js_message(handled, message, context)


def _on_editor_field_changed(note: Any) -> None:
    from . import editor as editor_glue
    from . import trigger_hooks

    trigger_hooks.on_note_changed(note)
    editor_glue.on_field_changed_by_user(note)


def _on_editor_did_unfocus_field(changed: bool, note: Any, _ord: int) -> bool:
    _on_editor_field_changed(note)
    return changed


def _on_browser_did_change_row(browser: Any) -> None:
    """With no card or several selected, Anki hides the editor and its page hears nothing: a clip repeated for ever."""
    if not browser.singleCard and browser.editor is not None and browser.editor.web is not None:
        browser.editor.web.eval("window.__snappy&&__snappy.quiet()")
    from . import editor as editor_glue

    editor_glue.on_browser_row(browser)


def _on_previewer_did_init(previewer: Any) -> None:
    """The preview plays the card itself: what the browser's editor plays ends."""
    editor = getattr(getattr(previewer, "_parent", None), "editor", None)
    if editor is not None and editor.web is not None:
        editor.web.eval("window.__snappy&&__snappy.quiet()")


def _on_browser_menus_did_init(browser: Any) -> None:
    from . import browser_menu

    browser_menu.add_actions(browser)


def _on_reviewer_page(content: Any, context: Any) -> None:
    from aqt.reviewer import Reviewer

    if isinstance(context, Reviewer):
        from . import runtime

        content.js.append(runtime.web_url("editor-review.js"))


def _on_card_will_show(text: str, card: Any, kind: str) -> str:
    from . import reviewer

    return reviewer.on_card_will_show(text, card, kind)


def _on_answer_gone(*_args: Any) -> None:
    from . import reviewer

    reviewer.close()


def _on_reviewer_menu(_reviewer: Any, menu: Any) -> None:
    from . import reviewer

    menu.addSeparator()
    action = menu.addAction("")
    reviewer.refresh(action)
    action.triggered.connect(lambda: reviewer.toggle())


def _on_field_filter(text: str, field: str, name: str, context: Any) -> str:
    if name != "aqe-audio-panel":
        return text
    from .review_targets import filter_html

    return filter_html(text, field, list(context.note().keys()))


def _on_card_layout(window: Any) -> None:
    from .card_templates import on_card_layout_will_show

    on_card_layout_will_show(window)


def _on_note_added(note: Any) -> None:
    from . import trigger_hooks

    trigger_hooks.on_note_added(note)


def _on_operation(changes: Any, initiator: Any) -> None:
    if changes.notetype:
        from . import settings_dialog

        settings_dialog.on_note_types_changed()
    if initiator is not None and changes.note_text:
        from . import new_editor, trigger_hooks

        trigger_hooks.on_operation(initiator)
        new_editor.on_operation(changes)


def _on_main_window_did_init() -> None:
    from . import runtime

    runtime.on_main_window_did_init()


def _on_profile_did_open() -> None:
    from . import runtime

    runtime.on_profile_did_open()


def _on_profile_will_close() -> None:
    from . import runtime

    runtime.shutdown(anki_asks=True)


def _on_addon_will_install(_manager: Any, addon: str) -> None:
    if addon == __name__:
        from . import runtime

        runtime.release_files()


def _on_addons_will_delete(_dialog: Any, addons: list[str]) -> None:
    for addon in addons:
        _on_addon_will_install(None, addon)


def _attach_debugger() -> None:
    """For developers (F-RUN-06): wait for a debugger on port 5678 when DEBUG_ANKI is set and debugpy is installed."""
    if not os.environ.get("DEBUG_ANKI"):
        return
    try:
        import debugpy  # type: ignore[import-not-found]
    except ImportError:
        logging.getLogger(__name__).warning("DEBUG_ANKI is set, but debugpy is not installed")
        return
    debugpy.listen(5678)
    debugpy.wait_for_client()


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
    from anki import hooks as anki_hooks
    from aqt import gui_hooks, mw

    assert mw is not None
    mw.addonManager.setWebExports(__name__, r"web/.*\.(js|webm|jpg)$")
    hooks = (
        (gui_hooks.editor_will_load_note, "editor_will_load_note", _on_editor_will_load_note, lambda js, *_: js),
        (gui_hooks.editor_did_init, "editor_did_init", _on_editor_did_init, lambda *_: None),
        (gui_hooks.webview_did_receive_js_message, "bridge", _on_js_message, lambda *_: (True, None)),
        (gui_hooks.editor_did_fire_typing_timer, "editor_typing", _on_editor_field_changed, lambda *_: None),
        (gui_hooks.add_cards_did_add_note, "note_added", _on_note_added, lambda *_: None),
        (gui_hooks.operation_did_execute, "operation", _on_operation, lambda *_: None),
        (gui_hooks.browser_did_change_row, "browser_row", _on_browser_did_change_row, lambda *_: None),
        (gui_hooks.previewer_did_init, "previewer", _on_previewer_did_init, lambda *_: None),
        (gui_hooks.browser_menus_did_init, "browser_menus", _on_browser_menus_did_init, lambda *_: None),
        (gui_hooks.webview_will_set_content, "page", _on_reviewer_page, lambda *_: None),
        (gui_hooks.card_will_show, "card_will_show", _on_card_will_show, lambda text, *_: text),
        (gui_hooks.reviewer_did_show_question, "question_shown", _on_answer_gone, lambda *_: None),
        (gui_hooks.reviewer_will_end, "reviewer_end", _on_answer_gone, lambda *_: None),
        (gui_hooks.reviewer_will_show_context_menu, "reviewer_menu", _on_reviewer_menu, lambda *_: None),
        (gui_hooks.addon_manager_will_install_addon, "install", _on_addon_will_install, lambda *_: None),
        (gui_hooks.addons_dialog_will_delete_addons, "delete", _on_addons_will_delete, lambda *_: None),
        (gui_hooks.card_layout_will_show, "card_layout", _on_card_layout, lambda *_: None),
        (
            gui_hooks.editor_did_unfocus_field,
            "editor_unfocus",
            _on_editor_did_unfocus_field,
            lambda changed, *_: changed,
        ),
    )
    for hook, name, fn, fallback in hooks:
        hook.append(_timed(name, _guarded(fn, fallback)))
    anki_hooks.field_filter.append(_guarded(_on_field_filter, lambda text, *_: text))  # also off the main thread
    gui_hooks.main_window_did_init.append(_timed("main_window_did_init", _on_main_window_did_init))
    gui_hooks.profile_did_open.append(_on_profile_did_open)
    gui_hooks.profile_will_close.append(_on_profile_will_close)


if aqt is not None and getattr(aqt, "mw", None) is not None:
    _attach_debugger()
    _register()
if TEST_MODE:
    MAIN_THREAD_WORK.append(("import", (time.perf_counter() - IMPORT_STARTED) * 1000, 0.0, 0.0))
