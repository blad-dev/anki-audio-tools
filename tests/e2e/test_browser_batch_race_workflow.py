"""Batch's controls while it runs (F-BAT-06). Ported from the original's e2e/test_browser_batch_race_workflow.py."""

from __future__ import annotations

from tests.e2e.browser_helpers import browser_dialog, choose, press, test_id
from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import basic_audio_note
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure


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


def test_batch_dialog_emits_saved_dpdfnet_aggressiveness(anki_mw, monkeypatch) -> None:
    started: list[dict] = []
    controller = import_runtime_addon_module(".batch_dialog").BatchController
    monkeypatch.setattr(controller, "_start", lambda self, command: started.append(command))
    configure(anki_mw, dpdfnet_attn_limit_db=18)
    note = basic_audio_note(anki_mw, "aqe_browser_batch_one.mp3")
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "denoise")
        press(dialog, "batch-denoise-algorithm-dpdfnet")
        chosen = f"document.querySelector('{test_id('batch-dpdfnet-attn-limit-db-18')}')?.ariaChecked"
        wait_for_js_condition(dialog, chosen, lambda value: value == "true", timeout=5.0)
        press(dialog, "batch-start")
        wait_for_condition(lambda: bool(started), timeout=5.0, message="Batch dialog did not emit a start request")
    assert started[0]["operation"] == "denoise"
    assert started[0]["parameters"] == {"denoise_algorithm": "dpdfnet", "dpdfnet_attn_limit_db": 18}


def test_the_browser_can_close_after_the_dialog_with_nothing_drawn_between(anki_mw) -> None:
    """The dialog's window stays, hidden. With OpenGL (Linux) the browser's page restores the current window when it
    goes, and Qt aborts Anki if that is a hidden one: "Failed to restore OpenGL context after clean-up"."""
    note = basic_audio_note(anki_mw, "aqe_browser_batch_one.mp3")
    with browser_dialog(anki_mw, note) as dialog:
        dialog.browser.hide()  # it draws nothing more
        choose(dialog, "batch-operation", "denoise")
        press(dialog, "batch-denoise-algorithm-dpdfnet")
        wait_for_condition(lambda: _draws_on() in (None, dialog.windowHandle()), timeout=5.0, message="not drawn")
        dialog.close()
        assert _draws_on() is None


def _draws_on() -> object:
    """The window of the current OpenGL context; None without one, as where Qt draws without OpenGL."""
    from PyQt6 import sip
    from PyQt6.QtGui import QGuiApplication, QOpenGLContext

    context = QOpenGLContext.currentContext()
    if context is None or context.surface() is None:
        return None
    at = sip.unwrapinstance(context.surface())
    # A QWindow is a QObject and then a QSurface, which is some bytes further on.
    return next((w for w in QGuiApplication.allWindows() if 0 <= at - sip.unwrapinstance(w) <= 32), "off the screen")
