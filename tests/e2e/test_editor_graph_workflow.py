"""Graphs drawn by themselves for every audio field: show_graph_by_default (F-GRA-09).

Ported from the original's e2e/test_editor_graph_workflow.py, test_editor_region_loop_graph_selection_workflow.py and
test_editor_region_loop_graph_repeat_workflow.py. The settings dialog comes later (M7), so the setting changes in the
config, which editors read when they load a note.
"""

from __future__ import annotations

import shutil
import time

import pytest
from PyQt6.QtTest import QTest

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.cursor_helpers import is_range, real_mp3, selection_pointer, shift_drag, wait_for_graph
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    status_js,
    three_audio_field_note,
    type_into_field,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import graph_js, wait_for_track
from tests.e2e.helpers import click_selector, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure, set_repeat, trusted_click, wait_for_playback


def _copies(anki_mw, *names: str) -> list[str]:
    source = real_mp3(anki_mw)
    for name in names:
        shutil.copyfile(source, source.with_name(name))
    return list(names)


def _close(editor, parent) -> None:
    editor.set_note(None)
    parent.close()


def test_show_graph_by_default_auto_analyzes_all_audio_fields(anki_mw) -> None:
    names = _copies(anki_mw, "default_graph_one.mp3", "default_graph_two.mp3", "default_graph_three.mp3")
    configure(anki_mw, show_graph_by_default=True)
    editor, parent = open_editor(anki_mw, three_audio_field_note(anki_mw, (names[0], names[1], names[2])))
    try:
        for ord_, name in enumerate(names):
            track = wait_for_track(editor, lambda state, name=name: state["sourceFilename"] == name, ord_)
            assert track["pitchPaths"] > 0
            assert (track["graphButtonLabel"], track["active"], track["hidden"]) == ("Redraw", True, False)
            assert track["analyses"] == 1
    finally:
        _close(editor, parent)


def test_a_new_user_sees_the_graph_without_a_click_and_play_plays_once(anki_mw) -> None:
    source = real_mp3(anki_mw)
    shipped = anki_mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID)
    anki_mw.addonManager.writeConfig(ADDON_NUMERIC_ID, shipped)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        assert wait_for_track(editor)["active"] is True
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing" and state["repeat"] is False)
        wait_for_playback(editor, lambda state: state["state"] == "stopped")
    finally:
        _close(editor, parent)


def test_manual_graph_after_clearing_default_graph_field_shows_error_without_analyzing(anki_mw) -> None:
    source = real_mp3(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, show_graph_by_default=True)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_track(editor, lambda state: state["sourceFilename"] == source.name)
        type_into_field(editor, "x", leave=True)
        wait_for_condition(lambda: "[sound:" not in note.fields[0], timeout=5.0, message="not cleared")
        click_selector(editor.web, button_selector("graph"), timeout=5.0)
        error = "AQE-MEDIA-001: No [sound:...] reference found in the current field."
        wait_for_js_condition(editor.web, status_js(), lambda text: text == error, timeout=5.0)
    finally:
        _close(editor, parent)


def test_show_graph_default_setting_change_applies_to_later_editor_loads(anki_mw) -> None:
    source = real_mp3(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, show_graph_by_default=True)
    editor, parent = open_editor(anki_mw, note)
    try:
        assert wait_for_track(editor)["active"] is True
    finally:
        _close(editor, parent)

    configure(anki_mw, show_graph_by_default=False)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        QTest.qWait(1000)
        state = wait_for_js_condition(editor.web, graph_js(), lambda value: value is not None, timeout=5.0)
        assert (state["active"], state["hidden"], state["hasTrack"]) == (False, True, False)
        assert state["graphButtonLabel"] == "Graph"
    finally:
        _close(editor, parent)


def test_graph_default_auto_analysis_supports_region_selection(anki_mw) -> None:
    source = real_mp3(anki_mw)
    configure(anki_mw, show_graph_by_default=True, repeat_playback_by_default=False)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        d = wait_for_track(editor)["durationMs"]
        shift_drag(editor, 0.2, 0.55)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.2 * d, 0.55 * d))
        selection_pointer(editor, "down", 0.55, "end")
        selection_pointer(editor, "move", 0.7)
        selection_pointer(editor, "up", 0.7)
        resized = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.2 * d, 0.7 * d))
        assert resized["endHandleVisible"] is True
    finally:
        _close(editor, parent)


def test_graph_default_repeat_can_be_turned_off_for_selected_region_playback(anki_mw) -> None:
    source = real_mp3(anki_mw)
    configure(anki_mw, show_graph_by_default=True, repeat_playback_by_default=True)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        d = wait_for_track(editor)["durationMs"]
        wait_for_playback(editor, lambda state: state["repeat"] is True)
        shift_drag(editor, 0.25, 0.5)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.5 * d))
        set_repeat(editor, False)
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing" and state["label"] == "Pause")
        wait_for_playback(editor, lambda state: state["state"] == "stopped" and state["label"] == "Play")
        finished = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.25 * d) <= 8)
        assert is_range(finished["selection"], 0.25 * d, 0.5 * d)
    finally:
        _close(editor, parent)


def test_passing_by_notes_asks_the_engine_for_no_graph(anki_mw) -> None:
    """New in v2: holding the arrow key in the browser costs nothing; only the note one stays on gets its graph."""
    names = _copies(anki_mw, *(f"default_graph_pass_{index}.mp3" for index in range(6)))
    notes = [basic_audio_note(anki_mw, name) for name in names]
    configure(anki_mw, show_graph_by_default=True)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        wait_for_track(editor)
        run_js(
            editor.web,
            "window.__asked = 0; const send = pycmd; window.pycmd = (m, ...rest) => {"
            ' if (m.includes(\'"cmd":"analyze"\')) __asked += 1; return send(m, ...rest); }',
        )
        longest = 0.0
        for _ in range(10):  # a slow machine stays on a note for longer than the page waits (50 ms): that says nothing
            run_js(editor.web, "window.__asked = 0")
            longest = 0.0
            for note in notes[1:]:
                since = time.monotonic()
                editor.set_note(note)
                QTest.qWait(25)
                longest = max(longest, time.monotonic() - since)
            wait_for_track(editor, lambda state: state["sourceFilename"] == names[-1])
            asked = wait_for_js_condition(editor.web, "window.__asked", lambda count: count is not None, timeout=5.0)
            if asked == 1:
                break
            assert longest > 0.04, f"{asked} graphs asked for"
            editor.set_note(notes[0])
            wait_for_track(editor, lambda state: state["sourceFilename"] == names[0])
        else:
            pytest.skip(f"this machine is too slow to pass by notes: {longest:.3f} s for one")
    finally:
        _close(editor, parent)
