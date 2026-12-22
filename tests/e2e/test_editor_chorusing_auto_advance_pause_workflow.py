"""Auto-advance turned on while a repeated selection is paused (F-CHO-04).

Ported from the original's e2e/test_editor_chorusing_auto_advance_pause_workflow.py.
"""

from __future__ import annotations

import pytest

from tests.e2e.cursor_helpers import shift_drag
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import wait_for_js_condition
from tests.e2e.marker_helpers import end_pass, open_marker_editor, play, set_auto_advance, wait_for_selection
from tests.e2e.playback_helpers import set_repeat, trusted_click, wait_for_playback

RUN = '[data-testid="sae-split-0-play-run-play"]'


@pytest.fixture
def paused(anki_mw):
    """Opens the clip with 600 to 1600 ms selected and Repeat on, and gives ways to play and pause it."""
    opened = []

    def _open(name: str, **config: object):
        editor, parent = open_marker_editor(anki_mw, name, **config)
        opened.append((editor, parent))
        shift_drag(editor, 0.3, 0.8)
        wait_for_selection(editor, 600, 1600)
        set_repeat(editor, True)
        return editor

    yield _open
    for editor, parent in opened:
        editor.set_note(None)
        parent.close()


def _pause(editor) -> None:
    trusted_click(editor, button_selector("play"))
    wait_for_playback(editor, lambda state: state["state"] == "paused")
    wait_for_selection(editor, 600, 1600)


def _play_from_menu(editor) -> None:
    trusted_click(editor, RUN)
    wait_for_playback(editor, lambda state: state["state"] == "playing")
    wait_for_selection(editor, 600, 1600)


def _advances(editor) -> None:
    start_ms = wait_for_selection(editor, 600, 1600)["selection"]["startMs"]
    assert end_pass(editor, start_ms)["passes"] == 1
    assert end_pass(editor, 500)["passes"] == 0
    wait_for_selection(editor, 500, 1600)


def test_play_split_auto_advance_after_paused_selected_repeat(paused) -> None:
    editor = paused("editor_auto_advance_after_pause.wav")
    play(editor)
    _pause(editor)
    set_auto_advance(editor, 2, close=False)
    _play_from_menu(editor)
    _advances(editor)


def test_play_split_auto_advance_after_split_repeat_pause(paused) -> None:
    editor = paused("editor_auto_advance_after_split_repeat_pause.wav")
    play(editor)
    start_ms = wait_for_selection(editor, 600, 1600)["selection"]["startMs"]
    assert end_pass(editor, start_ms)["passes"] == 0  # a plain repeat counts nothing
    _pause(editor)
    set_auto_advance(editor, 2, close=False)
    _play_from_menu(editor)
    _advances(editor)


def test_play_split_auto_advance_after_pausing_during_repeat_wait(paused) -> None:
    editor = paused("editor_auto_advance_after_repeat_wait_pause.wav", repeat_pause_seconds=5.0)
    play(editor)
    countdown = "document.querySelector('[data-testid=\"sae-graph-countdown-0\"]')?.textContent ?? ''"
    wait_for_js_condition(editor.web, countdown, lambda text: text == "5", timeout=5.0)
    _pause(editor)
    wait_for_js_condition(editor.web, countdown, lambda text: text == "", timeout=2.0)
    set_auto_advance(editor, 1, close=False)
    _play_from_menu(editor)
    # After its only pass it waits, already on the new selection, and counts down again.
    wait_for_selection(editor, 500, 1600)
    wait_for_js_condition(editor.web, countdown, lambda text: text == "5", timeout=5.0)
