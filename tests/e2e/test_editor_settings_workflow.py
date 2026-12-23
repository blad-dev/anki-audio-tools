"""Settings from the editor's toolbar (F-TB-03, F-TB-20).

Ported from the original's e2e/test_editor_integration.py and, for the repeat default, test_editor_graph_workflow.py.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings, settings_dialog
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    status_js,
    type_into_field,
)
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_track
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure, wait_for_playback
from tests.e2e.race_helpers import HeldReplies
from tests.e2e.test_editor_voice_recording_comparison_workflow import microphone, settle  # noqa: F401

REPEAT = "repeat-playback-by-default"


@contextmanager
def _editor_with_tone(anki_mw, name: str) -> Iterator[tuple]:
    source = Path(anki_mw.col.media.dir()) / name
    generate_tone(source, 0.8)
    note = basic_audio_note(anki_mw, name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("play"), timeout=10.0)
        yield editor, note
    finally:
        if settings_dialog() is not None:
            settings_dialog().close()
        editor.set_note(None)
        parent.close()


def _open_from_toolbar(editor):
    click_selector(editor.web, button_selector("settings"), timeout=5.0)
    wait_for_condition(lambda: settings_dialog() is not None, timeout=5.0, message="Settings did not open")
    _wait_for_status(editor, "Opened settings.")
    return settings_dialog()


def _wait_for_status(editor, text: str) -> None:
    wait_for_js_condition(editor.web, status_js(), lambda status: status == text, timeout=10.0)


def _drawn(command: str) -> str:
    """Whether a button shows an icon or its text."""
    node = f"document.querySelector({json.dumps(button_selector(command))})"
    return f"(n => n && (n.querySelector('svg') ? 'icon' : 'text'))({node})"


def test_visible_editor_buttons_can_hide_settings(anki_mw) -> None:
    visible = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["visible_editor_buttons"]
    configure(anki_mw, visible_editor_buttons=[button for button in visible if button != "aqe:settings"])
    with _editor_with_tone(anki_mw, "editor_hidden_settings_button.wav") as (editor, _note):
        gone = f"document.querySelector({json.dumps(button_selector('settings'))}) === null"
        wait_for_js_condition(editor.web, gone, lambda value: value is True, timeout=5.0)


def test_editor_settings_save_refreshes_current_editor_button_modes(anki_mw) -> None:
    modes = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["editor_button_modes"]
    modes = {**modes, "aqe:settings": "text", "aqe:show-file": "text"}
    configure(anki_mw, editor_button_modes=modes, show_graph_by_default=True)
    with _editor_with_tone(anki_mw, "editor_button_mode_refresh_source.wav") as (editor, _note):
        for command in ("settings", "show-file"):
            wait_for_js_condition(editor.web, _drawn(command), lambda drawn: drawn == "text", timeout=5.0)
        wait_for_track(editor)

        dialog = _open_from_toolbar(editor)
        click_selector(dialog, '[data-testid="button-settings-settings-mode-icon"]', timeout=5.0)
        save_settings(dialog)

        _wait_for_status(editor, "Closed settings.")
        wait_for_js_condition(editor.web, _drawn("settings"), lambda drawn: drawn == "icon", timeout=10.0)
        wait_for_js_condition(editor.web, _drawn("show-file"), lambda drawn: drawn == "text", timeout=1.0)
        wait_for_track(editor)
        _wait_for_status(editor, "Closed settings.")


def test_editor_settings_close_without_save_reports_closed_status(anki_mw) -> None:
    with _editor_with_tone(anki_mw, "editor_settings_close_status_source.wav") as (editor, _note):
        dialog = _open_from_toolbar(editor)
        click_selector(dialog, '[data-testid="settings-cancel"]', timeout=5.0)
        wait_for_condition(lambda: not dialog.isVisible(), timeout=5.0, message="Cancel did not close the window")
        _wait_for_status(editor, "Closed settings.")


def test_editor_settings_save_refreshes_current_editor_repeat_default(anki_mw) -> None:
    configure(anki_mw, repeat_playback_by_default=False, repeat_pause_seconds=0.0)
    with _editor_with_tone(anki_mw, "editor_settings_repeat_source.wav") as (editor, _note):
        wait_for_playback(editor, lambda state: state["repeat"] is False)
        dialog = _open_from_toolbar(editor)
        click_selector(dialog, '[data-testid="repeat-playback-by-default"]', timeout=5.0)
        run_js(
            dialog,
            "(n => { n.value = '1.2'; n.dispatchEvent(new Event('input', { bubbles: true })); })"
            "(document.querySelector('[data-testid=\"repeat-pause-seconds\"]'))",
        )
        save_settings(dialog)
        wait_for_playback(editor, lambda state: (state["repeat"], state["pause"]) == (True, 1.2), timeout=10.0)
        _wait_for_status(editor, "Closed settings.")


def test_an_edit_can_still_be_undone_after_settings_were_saved(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    name = "editor_settings_undo_source.wav"
    with _editor_with_tone(anki_mw, name) as (editor, note):
        click_and_wait_for_new_file(editor, note, media_dir, "faster", name)
        dialog = _open_from_toolbar(editor)
        click_selector(dialog, '[data-testid="repeat-playback-by-default"]', timeout=5.0)
        save_settings(dialog)
        _wait_for_status(editor, "Closed settings.")
        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(lambda: name in note.fields[0], timeout=10.0, message="the edit was not undone")


def test_the_editor_may_show_a_note_without_audio_when_settings_close(anki_mw) -> None:
    other = basic_audio_note(anki_mw, "none.wav")
    other.fields[0] = "no audio"
    anki_mw.col.update_note(other)
    with _editor_with_tone(anki_mw, "editor_settings_other_note.wav") as (editor, _note):
        dialog = _open_from_toolbar(editor)
        heard: list[bool] = []
        import_runtime_addon_module(".settings_dialog")._open[1].waiting.append(heard.append)  # another editor
        editor.set_note(other)
        click_selector(dialog, '[data-testid="repeat-playback-by-default"]', timeout=5.0)
        save_settings(dialog)
        assert heard == [True]


def test_settings_saved_during_an_edit_wait_for_it(anki_mw, monkeypatch) -> None:
    name = "editor_settings_busy.wav"
    with _editor_with_tone(anki_mw, name) as (editor, note):
        dialog = _open_from_toolbar(editor)
        held = HeldReplies(monkeypatch)
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        held.wait_arrived()
        click_selector(dialog, f'[data-testid="{REPEAT}"]', timeout=5.0)
        save_settings(dialog)
        held.allow_completion()
        wait_for_condition(lambda: name not in note.fields[0], timeout=10.0, message="the edit was dropped")
        _wait_for_status(editor, "Closed settings.")
        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(lambda: name in note.fields[0], timeout=10.0, message="the edit was not undone")


def test_audio_removed_during_an_edit_loses_its_toolbar_once_that_is_over(anki_mw, monkeypatch) -> None:
    """Without a further click: it stayed until the next one."""
    with _editor_with_tone(anki_mw, "editor_removed_meanwhile.wav") as (editor, _note):
        held = HeldReplies(monkeypatch)
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        held.wait_arrived()
        type_into_field(editor, "no audio", leave=True)
        held.allow_completion()
        shown = "document.querySelector('.sae-controls')?.dataset.saeSource ?? 'none'"
        wait_for_js_condition(editor.web, shown, lambda source: source == "none", timeout=5.0)


def test_settings_closed_during_a_recording_do_not_end_it(anki_mw, microphone) -> None:  # noqa: F811
    """The toolbar was free again then, without Stop, and the microphone went on."""
    record = button_selector("record-voice")
    configure(anki_mw, visible_editor_buttons=["aqe:play", "aqe:analyze", "aqe:record-voice", "aqe:settings"])
    with _editor_with_tone(anki_mw, "editor_settings_recording.wav") as (editor, _note):
        click_graph_and_wait(editor)
        dialog = _open_from_toolbar(editor)
        click_selector(editor.web, record, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        dialog.close()
        wait_for_condition(lambda: settings_dialog() is None, timeout=5.0)
        settle()
        assert microphone.calls == ["start"]
        click_selector(editor.web, record, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start", "stop"], timeout=5.0)


def test_audio_removed_by_hand_does_not_come_back_with_new_settings(anki_mw) -> None:
    shown = "document.querySelector('.sae-controls').dataset.saeSource ?? 'none'"
    with _editor_with_tone(anki_mw, "editor_settings_removed.wav") as (editor, _note):
        dialog = _open_from_toolbar(editor)
        type_into_field(editor, "no audio")
        wait_for_js_condition(editor.web, shown, lambda source: source == "none")
        click_selector(dialog, f'[data-testid="{REPEAT}"]', timeout=5.0)
        save_settings(dialog)
        _wait_for_status(editor, "Closed settings.")
        assert wait_for_js(editor.web, shown) == "none"


def test_a_hidden_window_keeps_what_was_changed(anki_mw) -> None:
    """Minimizing hides the page as closing does."""
    dialog = open_settings_dialog(anki_mw)
    checked = f"document.querySelector('[data-testid=\"{REPEAT}\"]')?.checked"
    before = wait_for_js(dialog, checked)
    click_selector(dialog, f'[data-testid="{REPEAT}"]', timeout=5.0)
    dialog.web.hide()
    wait_for_js_condition(dialog, "document.visibilityState", lambda state: state == "hidden")
    dialog.web.show()
    wait_for_js_condition(dialog, "document.visibilityState", lambda state: state == "visible")
    assert wait_for_js(dialog, checked) is not before
    dialog.close()
    wait_for_js_condition(dialog, "document.querySelector('.sae-settings') === null")


def test_another_profile_closes_the_window(anki_mw) -> None:
    dialog = open_settings_dialog(anki_mw)
    import_runtime_addon_module(".dialog_host").host().shutdown()
    assert settings_dialog() is None and not dialog.isVisible()
    assert open_settings_dialog(anki_mw) is dialog
    dialog.close()
