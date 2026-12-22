"""The Browse window's Cards menu entries (F-ENT-05), and what they open."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from . import runtime

BATCH = "Run Audio Batch Operation..."
READY_RETRY_MS = 50
READY_RETRIES = 100
logger = logging.getLogger(__name__)


def add_actions(browser: Any) -> None:
    action = browser.form.menu_Cards.addAction(BATCH)
    action.triggered.connect(lambda _checked=False: _after_saving(browser, _open_batch))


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
    else:
        browser.editor.web.evalWithCallback("typeof saveNow === 'function'", when_known)


def _open_batch(browser: Any) -> None:
    from .batch_dialog import field_groups, open_batch

    chosen = _chosen(browser, field_groups)
    if chosen is not None:
        open_batch(browser, *chosen)


def _chosen(browser: Any, field_groups: Callable[[Any, list[int]], list[Any]]) -> tuple[list[int], list[Any]] | None:
    """The selected cards' notes, each once, and their types' fields; None, said to the user, when there are none."""
    from aqt.utils import showWarning

    note_ids = list(dict.fromkeys(browser.selected_notes()))
    groups = field_groups(browser.mw.col, note_ids) if note_ids else []
    if not groups:
        problem = "The selected cards do not expose any note fields." if note_ids else "No cards are selected."
        showWarning(problem, parent=browser)
        return None
    return note_ids, groups
