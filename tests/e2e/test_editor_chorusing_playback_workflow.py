"""Back, Forward and auto-advance move the selection that plays (F-CHO-02..05).

Ported from the original's e2e/test_editor_chorusing_playback_workflow.py.
"""

from __future__ import annotations

from tests.e2e.cursor_helpers import shift_drag
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.marker_helpers import (
    click_marker,
    end_pass,
    open_marker_editor,
    play,
    set_auto_advance,
    step,
    wait_for_selection,
)


def test_chorusing_marker_navigation_selects_suffixes_for_normal_play(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_marker_navigation.wav")
    try:
        step(editor, "back", 1500)
        assert click_marker(editor, 0.625, expected_count=5) == [0, 500, 1000, 1250, 1500]
        wait_for_selection(editor, 1500, 2000)
        for start_ms in (1250, 1000, 500, 0):
            step(editor, "back", start_ms)
        step(editor, "forward", 500)
        play(editor)
        first_ms = wait_for_js_condition(
            editor.web, "window.__snappyTest.audio(0).currentTime * 1000", lambda ms: ms >= 499, timeout=5.0
        )
        assert first_ms < 900
        wait_for_selection(editor, 500, 2000)
    finally:
        editor.set_note(None)
        parent.close()


def test_chorusing_auto_advance_walks_suffixes_without_manual_navigation(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_auto_advance.wav")
    try:
        set_auto_advance(editor, 2)
        step(editor, "back", 1500)
        play(editor)
        seen = [end_pass(editor, start_ms) for start_ms in (1500, 1000, 1000, 500, 500, 0)]
        assert [(state["selection"]["startMs"], state["passes"]) for state in seen] == [
            (1500, 1),
            (1000, 0),
            (1000, 1),
            (500, 0),
            (500, 1),
            (0, 0),
        ]
        assert {state["selection"]["endMs"] for state in seen} == {2000}
    finally:
        editor.set_note(None)
        parent.close()


def test_chorusing_auto_advance_uses_live_html_progress_boundaries(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_auto_advance_live_boundary.wav")
    try:
        set_auto_advance(editor, 3)
        shift_drag(editor, 0.5, 0.75)
        wait_for_selection(editor, 1000, 1500)
        # Every pass the audio itself plays to the selection's end, counted by its jumps back.
        run_js(
            editor.web,
            """
            (() => {
              const audio = window.__snappyTest.audio(0) ?? null;
              window.__saePasses = [];
              let last = 0;
              const watch = () => {
                const audio = window.__snappyTest.audio(0), ms = audio ? audio.currentTime * 1000 : 0;
                if (ms < last - 250) window.__saePasses.push(Math.round(ms));
                last = ms;
                requestAnimationFrame(watch);
              };
              watch();
            })()
            """,
        )
        play(editor)
        jumps = wait_for_js_condition(
            editor.web,
            "window.__saePasses",
            lambda jumps: any(ms < 900 for ms in jumps),
            timeout=8.0,
        )
        # Two repeats of the user's selection, then the third pass's end moves it to the marker before.
        assert [ms >= 950 for ms in jumps] == [True, True, False], jumps
        assert wait_for_selection(editor, 500, 1500)["passes"] == 0
    finally:
        editor.set_note(None)
        parent.close()


def test_chorusing_auto_advance_handles_navigation_and_marker_edits(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_auto_advance_mixed.wav")
    try:
        set_auto_advance(editor, 2)
        step(editor, "back", 1500)
        play(editor)
        assert end_pass(editor, 1500)["passes"] == 1
        assert step(editor, "back", 1000)["passes"] == 0
        assert step(editor, "forward", 1500)["passes"] == 0
        assert step(editor, "back", 1000)["passes"] == 0
        assert end_pass(editor, 1000)["passes"] == 1

        assert click_marker(editor, 0.375, expected_count=5) == [0, 500, 750, 1000, 1500]
        assert wait_for_selection(editor, 1000, 2000)["passes"] == 1
        assert end_pass(editor, 750)["passes"] == 0
        assert end_pass(editor, 750)["passes"] == 1
        assert click_marker(editor, 0.375, expected_count=4) == [0, 500, 1000, 1500]
        assert wait_for_selection(editor, 750, 2000)["passes"] == 1
        assert end_pass(editor, 500)["passes"] == 0
    finally:
        editor.set_note(None)
        parent.close()
