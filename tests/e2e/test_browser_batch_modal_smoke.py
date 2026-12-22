"""Batch's window opens, blocks Anki and closes again (F-BAT-06).

Ported from the original's e2e/test_browser_batch_modal_smoke.py, where it had a modal loop of its own.
"""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

from tests.e2e.browser_helpers import browser_dialog
from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import basic_audio_note


def test_browser_batch_dialog_runs_and_finishes_real_modal_loop(anki_mw) -> None:
    holders = import_runtime_addon_module(".models").HOLDERS
    with browser_dialog(anki_mw, basic_audio_note(anki_mw, "browser_batch_smoke.wav")) as dialog:
        controller = dialog.controller
        assert QApplication.activeModalWidget() is dialog and controller in holders
        dialog.reject()
        assert not dialog.isVisible() and QApplication.activeModalWidget() is None
        assert dialog.controller is None and controller not in holders
        assert not controller.canceled()  # there was no run to cancel
