"""Batch's controls while it runs (F-BAT-06). Ported from the original's e2e/test_browser_batch_race_workflow.py."""

from __future__ import annotations

from tests.e2e.browser_helpers import browser_dialog, choose, press, test_id
from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import basic_audio_note
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_js_condition


def test_batch_dialog_running_controls_explain_disabled_tooltip(anki_mw, monkeypatch) -> None:
    controller = import_runtime_addon_module(".batch_dialog").BatchController
    monkeypatch.setattr(controller, "_start", lambda self, _command: None)  # it never ends
    note = basic_audio_note(anki_mw, "aqe_browser_batch_one.mp3")
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "remove_pauses")
        press(dialog, "batch-start")
        level = test_id("batch-pause-aggressiveness-aggressive")
        wait_for_js_condition(dialog, f"document.querySelector('{level}').disabled", lambda v: v is True, timeout=5.0)
        dialog.browser.hide()  # the test's pointer moves on the screen, and there it may be on top
        trusted_pointer_to_selector(dialog.web, level, click=False, disabled=True)
        wait_for_js_condition(
            dialog,
            "document.querySelector('.sae-tooltip:not([hidden])')?.textContent ?? ''",
            lambda text: (
                text.startswith("Aggressive\n")
                and "150 ms" in text
                and text.endswith("\n\nDisabled while the batch is running.")
            ),
            timeout=5.0,
        )
