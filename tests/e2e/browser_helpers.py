"""The Browse window and the dialogs its Cards menu opens, used as a user does.

Ported from the original's e2e/browser_workflow_helpers.py.
"""

from __future__ import annotations

import importlib
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import aqt
from anki.collection import SearchNode
from PyQt6.QtWidgets import QApplication

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition

BATCH = "Run Audio Batch Operation..."
EXPORT = "Export Audio..."
SETTLED_S = 0.3


def test_id(name: str) -> str:
    return f'[data-testid="{name}"]'


test_id.__test__ = False  # type: ignore[attr-defined]


@contextmanager
def no_keys_held(module_name: str, *, shift: bool = False) -> Iterator[None]:
    """With Shift Anki opens its experimental editor, and Qt may believe a key held that an earlier test pressed."""
    held = SimpleNamespace(shift=shift, control=False, alt=False, meta=False)
    with patch.object(importlib.import_module(module_name), "KeyboardModifiersPressed", lambda: held, create=True):
        yield


def open_browser(anki_mw, notes: tuple[Any, ...], *, new_editor: bool = False) -> Any:
    """The browser with exactly ``notes``, all selected."""
    wanted = {int(note.id) for note in notes}
    with no_keys_held("aqt.browser.browser", shift=new_editor):
        browser = aqt.dialogs.open("Browser", anki_mw, search=(SearchNode(nids={"ids": sorted(wanted)}),))
    browser.show()
    wait_for_condition(
        lambda: browser.isVisible() and browser.table.len() == sum(len(note.card_ids()) for note in notes),
        timeout=10.0,
        message="Browser did not open with exactly the requested notes",
    )

    since = [time.monotonic()]

    def selected() -> bool:
        """For a while, too: the browser may still search again, and then it selects one row."""
        if {int(value) for value in browser.selected_notes()} != wanted:
            browser.table.select_all()
            since[0] = time.monotonic()
        return time.monotonic() - since[0] > SETTLED_S

    wait_for_condition(selected, timeout=10.0, message="Browser did not select every requested note")
    return browser


def select_one(browser: Any, card_id: int) -> None:
    """Only this card, and for a while: the browser may still search again, and then it selects another row."""
    since = [time.monotonic()]

    def selected() -> bool:
        if [int(value) for value in browser.selected_cards()] != [int(card_id)]:
            browser.table.select_single_card(card_id)
            since[0] = time.monotonic()
        return time.monotonic() - since[0] > SETTLED_S

    wait_for_condition(selected, timeout=10.0, message="Browser did not select the card")


def close_browser(browser: Any) -> None:
    for last in (False, True):
        saved: list[bool] = []
        browser.editor.call_after_note_saved(lambda done=saved: done.append(True))
        wait_for_condition(lambda done=saved: bool(done), timeout=10.0, message="Browser editor did not save")
        if not last:
            browser.editor.set_note(None)
            browser.hide()
    browser.close()  # it saves once more, and only then goes
    wait_for_condition(
        lambda: aqt.dialogs._dialogs["Browser"][1] is None, timeout=10.0, message="the browser did not close"
    )


def trigger_cards_menu(browser: Any, label: str) -> None:
    next(action for action in browser.form.menu_Cards.actions() if action.text() == label).trigger()


def _shown() -> list[Any]:
    host = import_runtime_addon_module(".dialog_host").HostDialog
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, host) and w.isVisible()]


@contextmanager
def browser_dialog(anki_mw, *notes: Any, action: str = BATCH, ready: str = "batch-operation") -> Iterator[Any]:
    """The dialog that ``action`` opens over the browser with ``notes``; its ``controller`` knows of the run."""
    browser = open_browser(anki_mw, notes)
    dialog, others = None, _shown()  # Settings may be open
    try:
        trigger_cards_menu(browser, action)
        # It waits for the page of the browser's editor, which took a slow Mac of GitHub's more than 10 s to load.
        wait_for_condition(lambda: len(_shown()) > len(others), timeout=30.0, message="the menu opened no dialog")
        dialog = next(window for window in _shown() if window not in others)
        wait_for_js_condition(
            dialog, f"Boolean(document.querySelector('{test_id(ready)}'))", lambda value: value is True, timeout=10.0
        )
        dialog.browser = browser
        yield dialog
    finally:
        if dialog is not None:
            controller = dialog.controller
            dialog.close()
            if controller is not None:
                wait_for_condition(lambda: not controller.running, timeout=30.0, message="the run did not stop")
        close_browser(browser)


def choose(dialog: Any, name: str, value: str) -> None:
    """Pick ``value`` in the select with test id ``name``."""
    wait_for_js_condition(
        dialog,
        f"""(() => {{
          const node = document.querySelector({json.dumps(test_id(name))});
          if (!node) return null;
          node.value = {json.dumps(value)};
          node.dispatchEvent(new Event('change', {{ bubbles: true }}));
          return node.value;
        }})()""",
        lambda observed: observed == value,
        timeout=5.0,
    )


def press(dialog: Any, name: str, closed: Callable[[], bool] = lambda: False) -> None:
    click_selector(dialog, test_id(name), timeout=5.0, closed=closed)


def finish(dialog: Any, *, timeout: float = 45.0) -> list[str]:
    """Wait for the run's end; its log."""
    controller = dialog.controller
    wait_for_condition(lambda: controller.finished, timeout=timeout, message="the run did not finish")
    return controller.lines


def run_batch(dialog: Any, operation: str) -> list[str]:
    choose(dialog, "batch-operation", operation)
    press(dialog, "batch-start")
    return finish(dialog)
