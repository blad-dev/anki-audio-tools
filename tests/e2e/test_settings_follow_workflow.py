"""Whatever is open follows the settings just saved, wherever they were opened (F-TB-20; owner, 2026-12-24)."""

from __future__ import annotations

import json

import pytest
from PyQt6.QtTest import QTest

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings, settings_dialog
from tests.e2e.editor_helpers import button_selector
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_graph_state
from tests.e2e.helpers import click_selector, run_js, wait_for_condition, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure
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
