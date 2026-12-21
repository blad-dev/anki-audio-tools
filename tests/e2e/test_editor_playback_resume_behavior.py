"""Cursor placement, Play from the cursor, and resume (F-GRA-05, F-PLY-04).

Ported from the original's e2e/test_editor_playback_resume_behavior.py and the cursor scenarios of
test_editor_playback_workflow.py. They play real speech (``forvo_Vertrag.ogg``, 2.4 s) through the webview: the
original faked the audio clock and its backend; v2 plays the file itself and moves the cursor with the audio.
"""

from __future__ import annotations

from tests.e2e.cursor_helpers import (
    TOLERANCE_MS,
    audio_ms_js,
    drag_cursor,
    open_real_graph_editor,
    real_clip,
    wait_for_graph,
)
from tests.e2e.editor_helpers import button_selector, status_js
from tests.e2e.helpers import wait_for_js_condition
from tests.e2e.playback_helpers import stop_audio, trusted_click, wait_for_playback


def test_playback_starts_from_graph_positioned_cursor(anki_mw) -> None:
    source = real_clip(anki_mw)
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        drag_cursor(editor, 0.5)
        positioned = wait_for_graph(
            editor,
            lambda s: abs(s["cursorMs"] - track["durationMs"] / 2) <= TOLERANCE_MS and s["anchorMs"] == s["cursorMs"],
        )

        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        started = wait_for_js_condition(
            editor.web, audio_ms_js(), lambda ms: ms >= positioned["cursorMs"] - TOLERANCE_MS, timeout=5.0
        )

        assert started < positioned["cursorMs"] + 600  # it began at the cursor, not at 0 and ahead by a second
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_playback_completion_clears_status_and_returns_cursor_to_anchor(anki_mw) -> None:
    source = real_clip(anki_mw)
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        drag_cursor(editor, 300 / track["durationMs"])
        anchored = wait_for_graph(editor, lambda s: abs(s["anchorMs"] - 300) <= TOLERANCE_MS)

        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        wait_for_playback(editor, lambda state: state["state"] == "stopped", timeout=5.0)
        finished = wait_for_graph(editor, lambda s: s["cursorMs"] == anchored["anchorMs"])
        status = wait_for_js_condition(editor.web, status_js(), lambda text: text is not None)

        assert finished["anchorMs"] == anchored["anchorMs"]
        assert finished["progressMs"] == anchored["anchorMs"]
        assert status == ""
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_drag_while_playing_restarts_playback_from_released_cursor(anki_mw) -> None:
    source = real_clip(anki_mw)
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        trusted_click(editor, button_selector("play"))
        wait_for_graph(editor, lambda s: s["progressMs"] >= 200)
        drag_cursor(editor, 0.6)
        target = 0.6 * track["durationMs"]
        restarted = wait_for_graph(
            editor,
            lambda s: abs(s["anchorMs"] - target) <= TOLERANCE_MS and s["progressMs"] >= s["anchorMs"] - TOLERANCE_MS,
        )
        playback = wait_for_playback(editor, lambda state: state["state"] in {"playing", "stopped"})

        assert restarted["anchorMs"] > 1000
        assert playback["state"] == "playing" or restarted["progressMs"] >= restarted["anchorMs"]
        assert (
            wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= target - TOLERANCE_MS)
            >= target - TOLERANCE_MS
        )
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
