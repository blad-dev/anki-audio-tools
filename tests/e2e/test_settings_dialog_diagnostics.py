"""The Diagnostics & About tab (F-SET-05, F-RUN). Ported from the original's e2e/test_settings_dialog_diagnostics.py."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure

TAB = '[data-testid="settings-tab-diagnostics"]'


@pytest.fixture
def tab(anki_mw):
    dialog = open_settings_dialog(anki_mw)
    click_selector(dialog, TAB, timeout=5.0)
    yield dialog
    dialog.close()


def text_of(test_id: str) -> str:
    return f"document.querySelector('[data-testid=\"{test_id}\"]')?.textContent.trim()"


def wait_for_text(dialog, test_id: str, wanted: str, timeout: float = 5.0) -> str:
    return wait_for_js_condition(
        dialog, text_of(test_id), lambda value: value is not None and wanted in value, timeout=timeout
    )


def run_script(target, code: str) -> None:
    """As a script of the page: what goes wrong in one that Python evaluates, no page is told."""
    run_js(
        target, f"document.head.append(Object.assign(document.createElement('script'), {{text: {json.dumps(code)}}}))"
    )


def test_diagnostics_can_reveal_support_report_and_open_log_file(tab) -> None:
    runtime = import_runtime_addon_module(".runtime")
    file_reveal = import_runtime_addon_module(".file_reveal")
    failed = {"source": "/tmp/3d8ca69aee6.mp3", "steps": [{"op": "denoise", "algorithm": "rnnoise"}]}
    error = {"code": "AQE-AUDIO-001", "message": "RNNoise denoise failed."}
    runtime.diagnostics().job_failed("render", failed, error, [["ffmpeg", "-i", "3d8ca69aee6.mp3"]])

    shown: list[Path] = []
    with patch.object(file_reveal, "reveal", shown.append):
        click_selector(tab, '[data-testid="reveal-support-report"]', timeout=5.0)
        wait_for_condition(lambda: bool(shown), timeout=30.0, message="Support report file was not revealed")
        wait_for_text(tab, "diagnostics-message", f"Support report revealed: {shown[0]}")
        report = shown.pop().read_text(encoding="utf-8")

        click_selector(tab, '[data-testid="show-log-file"]', timeout=5.0)
        wait_for_condition(lambda: bool(shown), timeout=5.0)
        wait_for_text(tab, "diagnostics-message", f"Log file opened: {shown[0]}")

    assert shown == [runtime.log_path()]
    assert "3d8ca69aee6.mp3" in report
    assert "RNNoise denoise failed." in report
    assert "ffmpeg -i 3d8ca69aee6.mp3" in report
    assert '"DeepFilterNet": "ok"' in report


def test_diagnostics_can_open_check_media(anki_mw, tab) -> None:
    with patch("aqt.mediacheck.check_media_db") as check_media_db:
        click_selector(tab, '[data-testid="check-media"]', timeout=5.0)
        wait_for_condition(lambda: check_media_db.called, timeout=5.0)
    check_media_db.assert_called_once_with(anki_mw)


def test_the_health_check_tries_every_part_of_the_engine(anki_mw, tab) -> None:
    assert wait_for_text(tab, "health-message", "Not run yet")
    click_selector(tab, '[data-testid="run-health-check"]', timeout=5.0)
    wait_for_text(tab, "health-progress", "% - ")
    wait_for_text(tab, "health-message", "Health check completed", timeout=30.0)
    report = json.loads(wait_for_text(tab, "health-report", "checks"))
    assert report["collection"]["cards"] == anki_mw.col.card_count()
    assert report["engine"]["state"] == "Ready"
    assert len(report["engine"]["checks"]) == 16
    assert set(report["engine"]["checks"].values()) == {"ok"}


def test_a_health_check_that_ends_after_the_window_closed_says_nothing(anki_mw) -> None:
    dialog = open_settings_dialog(anki_mw)
    click_selector(dialog, TAB, timeout=5.0)
    click_selector(dialog, '[data-testid="run-health-check"]', timeout=5.0)
    wait_for_text(dialog, "health-message", "Running health check...")
    dialog.close()
    dialog = open_settings_dialog(anki_mw)
    try:
        click_selector(dialog, TAB, timeout=5.0)
        click_selector(dialog, '[data-testid="run-health-check"]', timeout=5.0)
        wait_for_text(dialog, "health-message", "Health check completed", timeout=30.0)
    finally:
        dialog.close()


def test_the_tab_follows_the_engine(tab) -> None:
    runtime = import_runtime_addon_module(".runtime")
    wait_for_text(tab, "runtime-status", "Ready", timeout=10.0)
    runtime.client().process.kill()
    wait_for_js_condition(tab, text_of("runtime-status"), lambda value: value == "Starting", timeout=5.0)
    wait_for_text(tab, "runtime-status", "Ready", timeout=10.0)


def test_debug_logging_takes_effect_when_saved(anki_mw) -> None:
    configure(anki_mw, debug_logging=True)
    diagnostics = import_runtime_addon_module(".runtime").diagnostics()
    diagnostics.set_debug(True)
    dialog = open_settings_dialog(anki_mw)
    click_selector(dialog, TAB, timeout=5.0)
    click_selector(dialog, '[data-testid="debug-logging"]', timeout=5.0)
    save_settings(dialog)
    assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["debug_logging"] is False
    assert logging.getLogger(ADDON_NUMERIC_ID).level == logging.INFO


@pytest.mark.allow_error_log("a page's error")
def test_an_error_of_the_page_is_shown_and_logged(tab) -> None:
    diagnostics = import_runtime_addon_module(".runtime").diagnostics()
    run_script(tab, "throw new Error('settings went wrong')")
    wait_for_selector(tab, '[data-testid="frontend-runtime-error"]', timeout=5.0)
    wait_for_text(tab, "frontend-runtime-error", "AQE-FRONTEND-999: The interface hit an unexpected error.")
    wait_for_condition(lambda: "settings went wrong" in str(diagnostics.latest_error), timeout=5.0)
    run_script(tab, "void Promise.reject(new Error('never caught'))")
    wait_for_condition(lambda: "never caught" in str(diagnostics.latest_error), timeout=5.0)


@pytest.mark.allow_error_log("a page's error")
def test_only_our_own_errors_in_the_editor_are_logged(anki_mw) -> None:
    generate_tone(Path(anki_mw.col.media.dir()) / "page_error.wav", 1.0)
    diagnostics = import_runtime_addon_module(".runtime").diagnostics()
    diagnostics.latest_error = None
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, "page_error.wav"))
    try:
        wait_for_selector(editor.web, button_selector("slower"), timeout=5.0)
        theirs = "{message: 'of another add-on', filename: '/_addons/other/web/a.js'}"
        run_js(editor.web, f"window.dispatchEvent(new ErrorEvent('error', {theirs}))")
        run_js(editor.web, "__snappy.startEdit = undefined")
        click_selector(editor.web, button_selector("slower"), timeout=5.0)
        wait_for_condition(lambda: diagnostics.latest_error is not None, timeout=5.0)
        assert "startEdit" in diagnostics.latest_error["event"]
        assert "/web/editor-core.js" in diagnostics.latest_error["event"]
    finally:
        editor.set_note(None)
        parent.close()
