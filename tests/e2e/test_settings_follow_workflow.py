"""Whatever is open follows the settings just saved, wherever they were opened (F-TB-20; owner, 2026-12-24)."""

from __future__ import annotations

import json

import pytest
from PyQt6.QtTest import QTest

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings, settings_dialog
from tests.e2e.editor_helpers import basic_audio_note, button_selector
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_graph_state
from tests.e2e.helpers import click_selector, run_js, wait_for_condition, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, set_repeat, trusted_click, wait_for_playback
from tests.e2e.reviewer_helpers import leave_review, prepare_reviewer, show_answer, wait_for_controls
from tests.e2e.test_editor_settings_workflow import _editor_with_tone
from tests.e2e.test_editor_voice_recording_comparison_workflow import microphone, settle  # noqa: F401

RECORD = button_selector("record-voice")
TOOLBAR = ["aqe:play", "aqe:analyze", "aqe:record-voice", "aqe:slower", "aqe:faster", "aqe:settings"]


def _there(selector: str) -> str:
    return f"!!document.querySelector({json.dumps(selector)})"


def _click(dialog, test_id: str) -> None:
    click_selector(dialog, f'[data-testid="{test_id}"]', timeout=5.0)


@pytest.fixture(autouse=True)
def _no_window_left(anki_mw):
    yield
    if settings_dialog() is not None:
        settings_dialog().may_close = None
        settings_dialog().close()


def test_apply_saves_and_leaves_the_window_open(anki_mw) -> None:
    """The next Apply, another editor's default and Cancel all go on from what was applied (SPEC C43)."""
    with _editor_with_tone(anki_mw, "follow_apply.wav") as (editor, _note):
        dialog = open_settings_dialog(anki_mw)
        waits = "document.querySelector('[data-testid=\"settings-apply\"]').disabled"
        for button, size in (("pitch-hum", 1.0), ("convert", 1.3)):
            assert wait_for_js(dialog, waits) is True
            _click(dialog, f"button-settings-{button}-visibility-show")
            if size != 1.0:
                run_js(
                    dialog,
                    "(n => { n.value = '130'; n.dispatchEvent(new Event('input', { bubbles: true })); })"
                    "(document.querySelector('[data-testid=\"size-slider\"]'))",
                )
            _click(dialog, "settings-apply")
            wait_for_js_condition(editor.web, f"!{_there(button_selector(button))}", bool, timeout=3.0)
            wait_for_js_condition(dialog, waits, bool, timeout=3.0)
            assert dialog.isVisible() and dialog.web.zoomFactor() == pytest.approx(size)
        runtime = import_runtime_addon_module(".runtime")
        runtime.save_config({**runtime.config(), "speed_step": 1.3})
        shown = "document.querySelector('[data-testid=\"speed-step\"]')?.value"
        wait_for_js_condition(dialog, shown, lambda value: value == "1.3", timeout=3.0)
        _click(dialog, "settings-cancel")
        wait_for_condition(lambda: settings_dialog() is None, timeout=5.0, message="it asked about nothing")
        assert runtime.config()["interface_size_percent"] == 130


def test_every_open_editor_shows_a_button_as_soon_as_it_is_switched_on(anki_mw) -> None:
    with (
        _editor_with_tone(anki_mw, "follow_one.wav") as (one, _),
        _editor_with_tone(anki_mw, "follow_two.wav") as (two, _note),
    ):
        assert wait_for_js(one.web, _there(RECORD)) is False
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "button-settings-record-play-yours-visibility-show")
        save_settings(dialog)
        for editor in (one, two):
            wait_for_js_condition(editor.web, _there(RECORD), bool, timeout=3.0)


def test_the_graph_the_attempts_and_the_sound_stay(anki_mw, microphone) -> None:  # noqa: F811
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    with _editor_with_tone(anki_mw, "follow_graph.wav") as (editor, _note):
        click_graph_and_wait(editor)
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        QTest.qWait(200)
        click_selector(editor.web, RECORD, timeout=5.0)
        attempts = "document.querySelectorAll('.sae-controls [data-sae-attempt]').length"
        wait_for_js_condition(editor.web, attempts, lambda count: count == 1, timeout=15.0)
        run_js(editor.web, "document.querySelector('.sae-graph').dataset.mine = '1'")
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "button-settings-undo-visibility-show")
        save_settings(dialog)
        wait_for_js_condition(editor.web, _there(button_selector("undo")), bool, timeout=3.0)
        assert wait_for_js(editor.web, "document.querySelector('.sae-graph')?.dataset.mine ?? ''") == "1"
        assert wait_for_js(editor.web, attempts) == 1
        label = f"document.querySelector({json.dumps(button_selector('graph'))}).dataset.saeGraph"
        assert wait_for_js(editor.web, label) == "redraw"
        assert wait_for_js(editor.web, f"document.querySelector({json.dumps(RECORD)}).disabled") is False


def test_record_draws_the_graph_first(anki_mw, microphone) -> None:  # noqa: F811
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    with _editor_with_tone(anki_mw, "follow_record_first.wav") as (editor, _note):
        assert wait_for_js(editor.web, f"document.querySelector({json.dumps(RECORD)}).disabled") is False
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        wait_for_graph_state(editor, lambda state: state["hasTrack"] and state["take"]["phase"] == "recording")
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_graph_state(editor, lambda state: state["take"]["phase"] == "ready", timeout=15.0)


def test_a_running_recording_goes_on_and_the_new_button_comes_after_it(anki_mw, microphone) -> None:  # noqa: F811
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    with _editor_with_tone(anki_mw, "follow_recording.wav") as (editor, _note):
        click_graph_and_wait(editor)
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "button-settings-undo-visibility-show")
        save_settings(dialog)
        settle()
        assert microphone.calls == ["start"]
        assert wait_for_js(editor.web, _there(button_selector("undo"))) is False
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start", "stop"], timeout=5.0)
        wait_for_js_condition(editor.web, _there(button_selector("undo")), bool, timeout=5.0)
        attempts = "document.querySelectorAll('.sae-controls [data-sae-attempt]').length"
        wait_for_js_condition(editor.web, attempts, lambda count: count == 1, timeout=15.0)


def test_a_drawn_graph_follows_its_new_defaults(anki_mw) -> None:
    with _editor_with_tone(anki_mw, "follow_defaults.wav") as (editor, _note):
        before = click_graph_and_wait(editor)["analyses"]
        config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
        import_runtime_addon_module(".runtime").save_config({**config, "graph_smoothness": "raw"})
        wait_for_graph_state(editor, lambda now: now["analyses"] == before + 1, timeout=5.0)
        settings = "__snappy.graphSettings(0).smoothness"
        assert wait_for_js(editor.web, settings) == "raw"


def test_the_buttons_beside_the_graph_follow_too(anki_mw) -> None:
    with _editor_with_tone(anki_mw, "follow_region.wav") as (editor, _note):
        click_graph_and_wait(editor)
        cut = button_selector("delete-selection")
        wait_for_js_condition(editor.web, _there(cut), bool, timeout=5.0)  # they come a frame after the graph
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "button-settings-delete-selection-visibility-show")
        save_settings(dialog)
        others = button_selector("copy-selection")
        wait_for_js_condition(editor.web, f"{_there(others)} && !{_there(cut)}", bool, timeout=5.0)


def test_a_default_saved_in_one_editor_reaches_the_others_and_the_settings_window(anki_mw) -> None:
    configure(anki_mw, speed_step=1.1)
    with (
        _editor_with_tone(anki_mw, "follow_default_one.wav") as (one, _),
        _editor_with_tone(anki_mw, "follow_default_two.wav") as (two, _note),
    ):
        dialog = open_settings_dialog(anki_mw)
        shown = "document.querySelector('[data-testid=\"speed-step\"]')?.value"
        wait_for_js_condition(dialog, shown, lambda value: value == "1.1", timeout=5.0)
        values = "{ cmd: 'defaults', note: __snappy.note, ord: 0, values: { speed_step: 1.3 } }"
        send = f"pycmd('snappy:' + JSON.stringify({values}))"
        run_js(one.web, send)
        wait_for_js_condition(two.web, "__snappy.quickValue(0, 'speed_step')", lambda value: value == 1.3, timeout=3.0)
        wait_for_js_condition(dialog, shown, lambda value: value == "1.3", timeout=3.0)


def test_apply_and_save_leave_a_default_saved_meanwhile_in_an_editor_alone(anki_mw) -> None:
    configure(anki_mw, speed_step=1.1)
    dialog = open_settings_dialog(anki_mw)
    runtime = import_runtime_addon_module(".runtime")
    shown = "document.querySelector('[data-testid=\"speed-step\"]')?.value"
    wait_for_js_condition(dialog, shown, lambda value: value == "1.1", timeout=5.0)
    _click(dialog, "button-settings-pitch-hum-visibility-show")
    wait_for_condition(lambda: dialog.controller.unsaved, timeout=3.0)
    runtime.save_config({**runtime.config(), "speed_step": 1.3})
    settle()
    assert wait_for_js(dialog, shown) == "1.1", "changes that are not saved yet stay on the page"
    _click(dialog, "settings-apply")
    wait_for_js_condition(dialog, shown, lambda value: value == "1.3", timeout=3.0)
    assert runtime.config()["speed_step"] == 1.3
    _click(dialog, "button-settings-convert-visibility-show")
    save_settings(dialog)
    assert runtime.config()["speed_step"] == 1.3


def test_settings_saved_while_a_recording_counts_down_reach_the_graph_after_it(anki_mw, microphone) -> None:  # noqa: F811
    configure(anki_mw, visible_editor_buttons=TOOLBAR, voice_recording_countdown_seconds=2)
    with _editor_with_tone(anki_mw, "follow_countdown.wav") as (editor, _note):
        before = click_graph_and_wait(editor)["analyses"]
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_graph_state(editor, lambda state: state["take"]["phase"] == "counting")
        runtime = import_runtime_addon_module(".runtime")
        runtime.save_config({**runtime.config(), "graph_smoothness": "raw"})
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        click_selector(editor.web, RECORD, timeout=5.0)
        wait_for_graph_state(editor, lambda state: (state["take"] or {}).get("phase") == "ready", timeout=15.0)
        wait_for_graph_state(editor, lambda state: state["analyses"] == before + 1, timeout=5.0)


def test_the_settings_window_shows_what_the_question_after_a_recording_saved(anki_mw, monkeypatch) -> None:
    offers = import_runtime_addon_module(".recordings_offer")
    monkeypatch.setattr(offers, "trash", lambda *_args: None)
    configure(anki_mw, recordings_after_note="ask")
    dialog = open_settings_dialog(anki_mw)
    offers.Offer(anki_mw, {"gone.wav"})._always()
    assert dialog.controller.shown["recordings_after_note"] == "trash"


def test_the_settings_window_stays_on_its_tab_when_an_editor_saves_a_default(anki_mw) -> None:
    configure(anki_mw, speed_step=1.1)
    with _editor_with_tone(anki_mw, "follow_tab.wav"):
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "settings-tab-presets")
        run_js(dialog, "document.querySelector('.sae-settings').dataset.old = '1'")
        runtime = import_runtime_addon_module(".runtime")
        runtime.save_config({**runtime.config(), "speed_step": 1.3})
        wait_for_js_condition(dialog, _there(".sae-settings:not([data-old])"), bool, timeout=3.0)
        reading = "document.querySelector('.sae-tab[aria-selected=\"true\"]').dataset.testid"
        assert wait_for_js(dialog, reading) == "settings-tab-presets"
        dialog.close()
        wait_for_condition(lambda: settings_dialog() is None, timeout=5.0)
        assert wait_for_js(open_settings_dialog(anki_mw), reading) == "settings-tab-general"


@pytest.mark.allow_native_playback(reviewer=True)
def test_the_review_screen_follows_its_setting_at_once(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=False)
    reviewer, _note, _clip, _ord = prepare_reviewer(anki_mw, "follow_review.mp3")
    show_answer(reviewer)
    assert wait_for_js(reviewer.web, _there(".sae-controls")) is False
    for wanted in (True, False):
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "enable-reviewer-editor")
        save_settings(dialog)
        if wanted:
            wait_for_controls(reviewer.web)
        wait_for_js_condition(reviewer.web, _there(".sae-controls"), lambda there, wanted=wanted: there is wanted)
    leave_review(anki_mw)


@pytest.mark.allow_native_playback(reviewer=True)
def test_the_review_setting_waits_for_an_edit_and_counts_more_than_an_earlier_hide(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    review, _note, _clip, _ord = prepare_reviewer(anki_mw, "follow_review_busy.mp3")
    show_answer(review)
    wait_for_controls(review.web)
    runtime, reviewer = import_runtime_addon_module(".runtime"), import_runtime_addon_module(".reviewer")

    def save(wanted: bool) -> None:
        runtime.save_config({**runtime.config(), "enable_reviewer_editor": wanted})

    session = import_runtime_addon_module(".editor_session").session_of(reviewer._editor)
    session.restoring = True  # an undo runs
    save(False)
    settle()
    assert wait_for_js(review.web, _there(".sae-controls")) is True
    session.restoring = False
    wait_for_js_condition(review.web, f"!{_there('.sae-controls')}", bool, timeout=5.0)
    save(True)
    wait_for_controls(review.web)
    reviewer.toggle()  # the menu's Hide audio editor
    wait_for_js_condition(review.web, f"!{_there('.sae-controls')}", bool, timeout=5.0)
    save(False)
    save(True)
    wait_for_controls(review.web)
    leave_review(anki_mw)


def test_an_open_menu_and_the_help_close_when_the_buttons_change(anki_mw) -> None:
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    runtime = import_runtime_addon_module(".runtime")
    with _editor_with_tone(anki_mw, "follow_menus.wav") as (editor, _note):
        for opener, opened in (
            ('.sae-controls [data-sae-menu="speed"]', ".sae-popover, .sae-menu"),
            (".sae-help", ".sae-help-body"),
        ):
            click_selector(editor.web, opener, timeout=5.0)
            wait_for_js_condition(editor.web, _there(opened), bool, timeout=5.0)
            shown = [*runtime.config()["visible_editor_buttons"]]
            runtime.save_config({**runtime.config(), "visible_editor_buttons": shown[:-1]})
            wait_for_js_condition(editor.web, f"!{_there(opened)}", bool, timeout=3.0)


@pytest.mark.allow_native_playback(reviewer=True)
def test_the_review_setting_never_shows_the_answer_to_a_question(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=False)
    reviewer, _note, _clip, _ord = prepare_reviewer(anki_mw, "follow_review_question.mp3")
    runtime = import_runtime_addon_module(".runtime")
    runtime.save_config({**runtime.config(), "enable_reviewer_editor": True})
    settle()
    assert reviewer.state == "question"
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    leave_review(anki_mw)


def test_the_number_of_steps_to_undo_follows_too(anki_mw) -> None:
    with _editor_with_tone(anki_mw, "follow_history.wav") as (editor, _note):
        ((sound,),) = import_runtime_addon_module(".editor").SESSIONS[editor].fields.values()
        runtime = import_runtime_addon_module(".runtime")
        assert sound.history_size != 3
        runtime.save_config({**runtime.config(), "editor_history_size": 3})
        wait_for_condition(lambda: sound.history_size == 3, timeout=3.0)


def test_a_playing_sound_keeps_its_pause_button_among_new_buttons(anki_mw) -> None:
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    runtime = import_runtime_addon_module(".runtime")
    with _editor_with_tone(anki_mw, "follow_playing.wav") as (editor, _note):
        play = f"document.querySelector({json.dumps(button_selector('play'))})"
        shown = f"{play}.ariaLabel || {play}.textContent"
        idle = wait_for_js(editor.web, shown)
        set_repeat(editor, True)
        trusted_click(editor, button_selector("play"))
        wait_for_js_condition(editor.web, shown, lambda now: now != idle, timeout=5.0)
        runtime.save_config({**runtime.config(), "visible_editor_buttons": [*TOOLBAR, "aqe:undo"]})
        wait_for_js_condition(editor.web, _there(button_selector("undo")), bool, timeout=3.0)
        assert wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert wait_for_js(editor.web, shown) != idle


def test_graphs_by_default_come_at_once_and_record_is_red_only_beside_one(anki_mw) -> None:
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    runtime = import_runtime_addon_module(".runtime")
    red = _there(".sae-controls[data-sae-drawn]")
    with _editor_with_tone(anki_mw, "follow_graphs.wav") as (editor, _note):
        assert wait_for_js(editor.web, red) is False
        runtime.save_config({**runtime.config(), "show_graph_by_default": True})
        wait_for_graph_state(editor, lambda state: state["hasTrack"], timeout=5.0)
        wait_for_js_condition(editor.web, red, bool, timeout=3.0)
        runtime.save_config({**runtime.config(), "show_graph_by_default": False})
        token = wait_for_js(editor.web, "__snappy.note")
        editor.set_note(basic_audio_note(anki_mw, "follow_graphs.wav"))
        wait_for_js_condition(editor.web, "__snappy.note", lambda now: now != token, timeout=5.0)
        wait_for_js_condition(editor.web, _there(RECORD), bool, timeout=5.0)
        assert wait_for_js(editor.web, red) is False


def test_the_engine_takes_the_new_number_of_files_at_once(anki_mw, monkeypatch) -> None:
    runtime = import_runtime_addon_module(".runtime")
    counts: list[int] = []
    monkeypatch.setattr(type(runtime.client()), "set_background_workers", lambda _self, count: counts.append(count))
    runtime.save_config({**runtime.config(), "batch_files_at_once": 1})
    assert counts == [1]


def test_triggers_offer_a_note_type_made_while_settings_are_open(anki_mw) -> None:
    from aqt.operations.notetype import add_notetype_legacy

    dialog = open_settings_dialog(anki_mw)
    _click(dialog, "settings-tab-triggers")
    _click(dialog, "trigger-add")
    made = anki_mw.col.models.copy(anki_mw.col.models.by_name("Basic"), add=False)
    made["name"] = "Made meanwhile"
    add_notetype_legacy(parent=anki_mw, notetype=made).run_in_background()
    wait_for_js_condition(dialog, "document.body.textContent.includes('Made meanwhile')", bool, timeout=5.0)


def test_new_graph_buttons_leave_the_attempts_on_the_graph(anki_mw, microphone) -> None:  # noqa: F811
    configure(anki_mw, visible_editor_buttons=TOOLBAR)
    count = "document.querySelectorAll('.sae-controls [data-sae-attempt]').length"
    with _editor_with_tone(anki_mw, "settings_follow_attempts_look.wav") as (editor, _note):
        click_graph_and_wait(editor)
        run_js(editor.web, f"document.querySelector({RECORD!r}).click()")
        wait_for_js_condition(editor.web, f"document.querySelector({RECORD!r}).title", lambda t: "Stop" in str(t))
        run_js(editor.web, f"document.querySelector({RECORD!r}).click()")
        wait_for_js_condition(editor.web, count, lambda found: found == 1, timeout=15.0)
        dialog = open_settings_dialog(anki_mw)
        _click(dialog, "button-settings-delete-selection-visibility-show")
        run_js(editor.web, "window.graphBefore = document.querySelector('.sae-graph')")
        save_settings(dialog)
        now = "document.querySelector('.sae-graph')"
        wait_for_js_condition(editor.web, f"!!{now} && {now} !== window.graphBefore", bool, timeout=10.0)
        assert wait_for_js(editor.web, count) == 1
        assert wait_for_js(editor.web, "document.querySelectorAll('.sae-compare').length") == 1


def _changed_dialog(anki_mw):
    dialog = open_settings_dialog(anki_mw)
    controller = import_runtime_addon_module(".settings_dialog")._open[1]
    there = "!!document.querySelector('[data-testid=volume-step-db]')"
    wait_for_js_condition(dialog, there, bool, timeout=10.0)
    script = "(() => { const n = document.querySelector('[data-testid=volume-step-db]'); n.value = '7';"
    run_js(dialog, script + " n.dispatchEvent(new Event('input', { bubbles: true })); })()")
    wait_for_condition(lambda: controller.unsaved, timeout=5.0)
    return dialog


@pytest.mark.parametrize("answer", ["Cancel", "Discard", "Save"])
def test_quitting_anki_asks_about_unsaved_settings(anki_mw, monkeypatch, answer) -> None:
    """Quitting and changing the profile tell the add-ons, and then close every window that Anki knows. A Cancel there
    keeps Anki open, and the add-on works on."""
    import aqt
    from PyQt6.QtWidgets import QMessageBox

    runtime = import_runtime_addon_module(".runtime")
    before = runtime.config()["volume_step_db"]
    dialog, asked, goes_on = _changed_dialog(anki_mw), [], []
    button = getattr(QMessageBox.StandardButton, answer)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_more: asked.append(1) or button)
    monkeypatch.setattr(anki_mw, "unloadCollection", lambda _done: aqt.dialogs.closeAll(lambda: goes_on.append(True)))
    anki_mw.unloadProfile(lambda: None)
    if answer == "Cancel":
        QTest.qWait(300)
        assert dialog.isVisible() and goes_on == []
        monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_more: QMessageBox.StandardButton.Discard)
        dialog.reject()  # later, by itself: Anki does not quit after all
        QTest.qWait(100)
        assert goes_on == [] and aqt.dialogs.allClosed()
        with _editor_with_tone(anki_mw, "settings_follow_quit.wav") as (editor, _note):
            click_graph_and_wait(editor)
        return
    wait_for_condition(lambda: goes_on == [True], timeout=5.0)
    assert asked == [1] and not dialog.isVisible() and aqt.dialogs.allClosed()
    assert runtime.config()["volume_step_db"] == (7 if answer == "Save" else before)


def test_a_save_that_fails_while_quitting_quits_no_later(anki_mw, monkeypatch) -> None:
    import aqt
    from PyQt6.QtWidgets import QMessageBox

    runtime = import_runtime_addon_module(".runtime")
    write, goes_on = runtime.save_config, []
    dialog = _changed_dialog(anki_mw)

    def full(_new) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(runtime, "save_config", full)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_more: QMessageBox.StandardButton.Save)
    aqt.dialogs.closeAll(lambda: goes_on.append(True))
    error = "document.querySelector('[data-testid=save-error]')?.textContent ?? ''"
    wait_for_js_condition(dialog, error, lambda text: "No space left on device" in str(text), timeout=5.0)
    monkeypatch.setattr(runtime, "save_config", write)
    save_settings(dialog)
    assert goes_on == []


@pytest.mark.allow_native_playback(reviewer=True)
def test_a_card_shown_anew_says_that_it_ended_the_recording(anki_mw, microphone) -> None:  # noqa: F811
    from aqt.operations.tag import add_tags_to_notes
    from aqt.utils import closeTooltip

    configure(anki_mw, enable_reviewer_editor=True, visible_editor_buttons=TOOLBAR)
    reviewer, note, _clip, _ord = prepare_reviewer(anki_mw, "settings_follow_shown_anew.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    record = """document.querySelector('.sae-controls [data-sae-command="record-voice"]')"""
    wait_for_js_condition(reviewer.web, f"!!{record}", bool, timeout=5.0)
    run_js(reviewer.web, f"{record}.click()")
    status = "document.querySelector('.sae-status')?.textContent ?? ''"
    wait_for_js_condition(reviewer.web, status, lambda text: str(text).startswith("Recording"), timeout=15.0)
    add_tags_to_notes(parent=anki_mw, note_ids=[note.id], space_separated_tags="x").run_in_background()
    QTest.qWait(700)
    reviewer.refresh_if_needed()  # Anki does it when its main window has the focus
    ended = "The note was loaded again, and that ended the recording."
    wait_for_js_condition(reviewer.web, status, lambda text: text == ended, timeout=5.0)
    assert microphone.calls == ["start", "cancel"]
    closeTooltip()  # Anki's word about the tag
    leave_review(anki_mw)


def test_settings_that_could_not_be_written_can_be_saved_again(anki_mw, monkeypatch) -> None:
    runtime = import_runtime_addon_module(".runtime")
    write = runtime.save_config

    def full(_new) -> None:
        raise OSError("No space left on device")

    dialog = _changed_dialog(anki_mw)
    monkeypatch.setattr(runtime, "save_config", full)
    _click(dialog, "settings-save")
    error = "document.querySelector('[data-testid=save-error]')?.textContent ?? ''"
    wait_for_js_condition(dialog, error, lambda text: "No space left on device" in str(text), timeout=5.0)
    assert dialog.isVisible()
    monkeypatch.setattr(runtime, "save_config", write)
    save_settings(dialog)
    assert runtime.config()["volume_step_db"] == 7
