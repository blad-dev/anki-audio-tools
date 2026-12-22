"""The Browse window's Cards menu entries (F-ENT-05), and what they open."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from . import runtime
from .l10n import tr

BATCH = tr("Run Audio Batch Operation...")
EXPORT = tr("Export Audio...")
READY_RETRY_MS = 50
READY_RETRIES = 100
logger = logging.getLogger(__name__)


def add_actions(browser: Any) -> None:
    for text, opened in ((BATCH, _open_batch), (EXPORT, _open_export)):
        action = browser.form.menu_Cards.addAction(text)
        action.triggered.connect(lambda _checked=False, opened=opened: _after_saving(browser, opened))


def _after_saving(browser: Any, opened: Callable[[Any], None], retries: int = READY_RETRIES) -> None:
    """What is typed in the browser's editor belongs to the note first. Its page may still be loading."""
    from aqt.qt import QTimer

    def open_now() -> None:
        runtime.main_thread_work("browser_dialog")(opened)(browser)

    def when_known(ready: object) -> None:
        if ready:
            browser.editor.call_after_note_saved(open_now)
        elif retries > 0:
            QTimer.singleShot(READY_RETRY_MS, lambda: _after_saving(browser, opened, retries - 1))
        else:
            logger.warning("the browser's editor did not get ready to save")
            open_now()

    if browser.editor is None:
        open_now()
    elif browser.editor.web is None:
        logger.info("the browser was closed before its editor got ready")
    else:
        browser.editor.web.evalWithCallback("typeof saveNow === 'function'", when_known)


def _open_batch(browser: Any) -> None:
    from .batch_dialog import field_groups, open_batch

    chosen = _chosen(browser, field_groups)
    if chosen is not None:
        open_batch(browser, *chosen)


def _open_export(browser: Any) -> None:
    from .batch_dialog import field_groups
    from .export import fields_with_audio, read_notes
    from .export_dialog import open_export

    chosen = _chosen(browser, field_groups)
    if chosen is None:
        return
    note_ids, groups = chosen
    col = browser.mw.col

    def opened(future: Any) -> None:
        if browser.isVisible():
            open_export(browser, note_ids, groups, future.result())

    # Which fields have audio is in the notes' texts: read off the main thread, for there may be thousands (P7).
    browser.mw.taskman.run_in_background(
        lambda: fields_with_audio(read_notes(col, note_ids)), runtime.main_thread_work("browser_dialog")(opened)
    )


def _chosen(browser: Any, field_groups: Callable[[Any, list[int]], list[Any]]) -> tuple[list[int], list[Any]] | None:
    """The selected cards' notes, each once, and their types' fields; None, said to the user, when there are none."""
    from aqt.utils import showWarning

    note_ids = list(dict.fromkeys(browser.selected_notes()))
    groups = field_groups(browser.mw.col, note_ids) if note_ids else []
    if not groups:
        problem = tr("The selected cards do not expose any note fields.") if note_ids else tr("No cards are selected.")
        showWarning(problem, parent=browser)
        return None
    return note_ids, groups
