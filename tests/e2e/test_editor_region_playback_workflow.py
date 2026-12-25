"""Playing a selection: one-shot, repeat, pause and resume, resize while playing (F-PLY-02, F-PLY-04, F-GRA-06).

Ported from the original's region_loop_*, region_resize, cursor_selection_playback and zoom playback scenarios. They
play real speech (``forvo_Vertrag.ogg``, 2.4 s, and an MP3 of it) through the webview and sample the audio element
every 20 ms instead of faking its clock. The Ogg is there on purpose: Chromium can't seek in it (seekable.ts).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.cursor_helpers import (
    TOLERANCE_MS,
    audio_ms_js,
    drag_cursor,
    drag_handle,
    ffmpeg_convert,
    graph_state,
    is_range,
    open_real_graph_editor,
    plain_drag,
    played,
    pointer,
    real_clip,
    real_mp3,
    selection_pointer,
    shift_click,
    shift_drag,
    trace_audio,
    wait_for_graph,
    wraps,
)
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, set_repeat, stop_audio, trusted_click, wait_for_playback

HEARD = "window.__trace.filter(([, paused]) => !paused).map(([ms]) => ms)"
M4A = Path(__file__).resolve().parent / "fixtures" / "audio" / "59ee74246d5fa0664820df3d6f5fc8bfb4bf79dd.m4a"


def _play(editor) -> None:
    trusted_click(editor, button_selector("play"))


def _state(editor, name: str, ord_: int = 0, timeout: float = 6.0) -> None:
    wait_for_playback(editor, lambda state: state["state"] == name, ord_, timeout=timeout)


def _first_heard(editor) -> int:
    """The position of the first sample taken while the audio plays."""
    first = "(window.__trace.find(([, paused]) => !paused) ?? [null])[0]"
    return wait_for_js_condition(editor.web, first, lambda ms: ms is not None, timeout=5.0)


def _wait_for_wraps(editor, count: int) -> list[int]:
    """The positions heard until a repeat has started ``count`` passes again."""
    return wait_for_js_condition(editor.web, HEARD, lambda heard: len(wraps(heard)) >= count, timeout=10.0)


def _close(editor, parent) -> None:
    stop_audio(editor)
    editor.set_note(None)
    parent.close()


@pytest.mark.parametrize(
    ("kind", "start", "end"),
    [
        pytest.param("ogg", 0.25, 0.625, id="ogg-middle"),
        pytest.param("mp3", 0.25, 0.625, id="mp3-middle"),
        pytest.param("ogg", 0.0, 1.0, id="ogg-full-explicit"),
        pytest.param("ogg", 0.0, 0.25, id="ogg-near-start"),
        pytest.param("ogg", 0.75, 1.0, id="ogg-near-end"),
    ],
)
def test_selected_one_shot_playback_respects_region_boundaries(anki_mw, kind: str, start: float, end: float) -> None:
    source = real_mp3(anki_mw) if kind == "mp3" else real_clip(anki_mw)
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    d = track["durationMs"]
    try:
        shift_drag(editor, start, end)
        wait_for_graph(editor, lambda s: is_range(s["selection"], start * d, end * d))
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        _state(editor, "stopped")
        heard = played(editor)
        assert heard and min(heard) >= start * d - TOLERANCE_MS
        assert max(heard) <= end * d + 3 * TOLERANCE_MS  # it stopped at the selection's end
        finished = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - start * d) <= TOLERANCE_MS)
        assert is_range(finished["selection"], start * d, end * d)
    finally:
        _close(editor, parent)


def test_full_cover_repeat_playback_starts_from_moved_cursor(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        drag_cursor(editor, 0.5)
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.5 * d) <= TOLERANCE_MS)
        set_repeat(editor, True)
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.5 * d) <= 2 * TOLERANCE_MS
        started = wait_for_graph(editor, lambda s: True)
        assert is_range(started["selection"], 0, d)  # the whole clip stays selected
    finally:
        _close(editor, parent)


def test_paused_selected_one_shot_reposition_restarts_and_completion_resets(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.75)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 200)
        _play(editor)
        _state(editor, "paused")
        plain_drag(editor, 0.5, 0.5)
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.5 * d) <= 2)
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.5 * d) <= 2 * TOLERANCE_MS  # from the new cursor
        _state(editor, "stopped")
        assert max(played(editor)) <= 0.75 * d + 3 * TOLERANCE_MS
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.25 * d) <= TOLERANCE_MS)  # back at the selection's start
    finally:
        _close(editor, parent)


def test_paused_full_playback_uses_new_selection_start_after_shift_drag(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        drag_cursor(editor, 0.1)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.1 * d + 300)
        _play(editor)
        _state(editor, "paused")
        shift_drag(editor, 0.25, 0.65)
        selected = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.65 * d))
        assert abs(selected["cursorMs"] - 0.25 * d) <= 2
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.25 * d) <= 2 * TOLERANCE_MS
        _play(editor)
        _state(editor, "paused")
    finally:
        _close(editor, parent)


def test_clearing_selection_while_paused_replays_full_audio_from_cursor(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 300)
        _play(editor)
        _state(editor, "paused")
        plain_drag(editor, 0.45, 0.45)
        repositioned = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.45 * d) <= 2)
        shift_click(editor, 0.45)
        cleared = wait_for_graph(editor, lambda s: s["selection"] is None)
        assert cleared["cursorMs"] == repositioned["cursorMs"]
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.45 * d) <= 2 * TOLERANCE_MS
        _state(editor, "stopped")
        assert max(played(editor)) > 0.65 * d + 3 * TOLERANCE_MS  # on past the old selection's end, to the clip's
    finally:
        _close(editor, parent)


def test_selected_repeat_loops_from_the_selection_start(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.5)
        set_repeat(editor, True)
        trace_audio(editor)
        _play(editor)
        positions = _wait_for_wraps(editor, 2)
        assert max(positions) <= 0.5 * d + 3 * TOLERANCE_MS
        for restart in wraps(positions):
            assert abs(restart - 0.25 * d) <= 2 * TOLERANCE_MS
    finally:
        _close(editor, parent)


def test_selected_repeat_play_after_pause_restarts_from_selection_start(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 300)
        _play(editor)
        paused = wait_for_graph(editor, lambda s: s["cursorMs"] > 0.25 * d + TOLERANCE_MS)
        _state(editor, "paused")
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        first = _first_heard(editor)
        assert abs(first - 0.25 * d) <= 2 * TOLERANCE_MS < paused["cursorMs"] - 0.25 * d + TOLERANCE_MS
    finally:
        _close(editor, parent)


@pytest.mark.parametrize("everything", [False, True], ids=["nothing-selected", "everything-selected"])
def test_full_region_repeat_resume_loops_from_beginning(anki_mw, everything: bool) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    try:
        if everything:
            shift_drag(editor, 0.0, 1.0)
        else:
            shift_click(editor, 0.5)
            wait_for_graph(editor, lambda s: s["selection"] is None)
        set_repeat(editor, True)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 700)
        _play(editor)
        paused = wait_for_graph(editor, lambda s: s["cursorMs"] > TOLERANCE_MS)
        _state(editor, "paused")
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert _first_heard(editor) >= paused["cursorMs"] - TOLERANCE_MS  # the pause is resumed, not restarted
        positions = _wait_for_wraps(editor, 1)
        assert all(abs(restart) <= 2 * TOLERANCE_MS for restart in wraps(positions))  # and loops from 0
        assert (wait_for_graph(editor, lambda s: True)["selection"] is not None) is everything
    finally:
        _close(editor, parent)


def test_selected_non_repeat_resume_completion_resets_to_selection_start(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        # The page presses Pause itself: a click of ours came so late on a slow Mac that nothing was left to resume.
        run_js(
            editor.web,
            f"""(() => {{ const timer = setInterval(() => {{
                if (!(window.__snappyTest.audio(0)?.currentTime * 1000 >= {0.25 * d + 300})) return;
                clearInterval(timer);
                document.querySelector({json.dumps(button_selector("play"))}).click();
            }}, 10); }})()""",
        )
        _play(editor)
        paused = wait_for_graph(editor, lambda s: s["cursorMs"] > 0.25 * d + TOLERANCE_MS)
        _state(editor, "paused")
        trace_audio(editor)
        _play(editor)
        assert _first_heard(editor) >= paused["cursorMs"] - TOLERANCE_MS
        _state(editor, "stopped")
        finished = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.25 * d) <= TOLERANCE_MS)
        assert is_range(finished["selection"], 0.25 * d, 0.65 * d)
    finally:
        _close(editor, parent)


def test_resize_while_playing_restarts_progress_from_resized_region_start(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 150)
        selection_pointer(editor, "down", 0.65, "end")
        wait_for_js_condition(editor.web, "window.__snappyTest.audio(0).paused", lambda paused: paused is True)
        pointer(editor, "move", 0.85)
        draft = wait_for_graph(editor, lambda s: is_range(s["draft"], 0.25 * d, 0.85 * d))
        frozen = wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 0)
        run_js(editor.web, "new Promise((resolve) => setTimeout(resolve, 250))")
        assert abs(wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 0) - frozen) <= 20
        assert draft["selection"] is not None
        trace_audio(editor)
        pointer(editor, "up", 0.85)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.85 * d))
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.25 * d) <= 2 * TOLERANCE_MS  # from the region's start
        _state(editor, "stopped")
        assert max(played(editor)) <= 0.85 * d + 3 * TOLERANCE_MS
    finally:
        _close(editor, parent)


def test_resize_paused_and_repeat_playback_use_updated_boundaries(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 150)
        _play(editor)
        _state(editor, "paused")
        drag_handle(editor, "start", 0.25, 0.1)
        wait_for_graph(
            editor, lambda s: is_range(s["selection"], 0.1 * d, 0.65 * d) and abs(s["cursorMs"] - 0.1 * d) <= 2
        )
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.1 * d) <= 2 * TOLERANCE_MS
        _play(editor)
        _state(editor, "paused")
        set_repeat(editor, True)
        drag_handle(editor, "end", 0.65, 0.85)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.1 * d, 0.85 * d))
        trace_audio(editor)
        _play(editor)
        positions = _wait_for_wraps(editor, 1)
        assert max(positions) <= 0.85 * d + 3 * TOLERANCE_MS
        assert all(abs(restart - 0.1 * d) <= 2 * TOLERANCE_MS for restart in wraps(positions))
    finally:
        _close(editor, parent)


def test_selected_repeat_loops_pauses_restarts_and_can_finish_current_pass(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        trace_audio(editor)
        _play(editor)
        _wait_for_wraps(editor, 3)
        _play(editor)
        _state(editor, "paused")
        paused = wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 0)
        run_js(editor.web, "window.__waited = false; setTimeout(() => (window.__waited = true), 350)")
        wait_for_js_condition(editor.web, "window.__waited", lambda done: done is True)
        assert wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 0) == paused
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.25 * d) <= 2 * TOLERANCE_MS
        set_repeat(editor, False)  # the pass that plays is finished, then it stops
        _state(editor, "stopped")
        assert max(played(editor)) >= 0.65 * d - 2 * TOLERANCE_MS
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.25 * d) <= 2)
    finally:
        _close(editor, parent)


def test_selected_repeat_restarts_from_segment_start_after_repositioned_paused_cursor(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        run_js(editor.web, f"window.__snappyTest.setViewport(0, {0.2 * d}, {0.7 * d})")
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 150)
        _play(editor)
        _state(editor, "paused")
        plain_drag(editor, 0.45, 0.45)
        moved = wait_for_graph(editor, lambda s: s["cursorMs"] > 0.25 * d + 2 * TOLERANCE_MS)
        assert is_range(moved["selection"], 0.25 * d, 0.65 * d)
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert abs(_first_heard(editor) - 0.25 * d) <= 2 * TOLERANCE_MS
    finally:
        _close(editor, parent)


def test_selected_repeat_waits_configured_pause_between_html_loop_passes(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw), repeat_pause_seconds=0.6)
    d = track["durationMs"]
    countdown = """(() => {
      const node = document.querySelector('[data-testid="sae-graph-countdown-0"]');
      return [node?.textContent ?? null, node?.getAttribute("aria-label") ?? null, window.__snappyTest.audio(0).paused];
    })()"""
    try:
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        trace_audio(editor)
        _play(editor)
        waiting = wait_for_js_condition(editor.web, countdown, lambda value: value[0] is not None, timeout=5.0)
        assert waiting == ["1", "Repeating in 1s", True]
        state = wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert state["label"] == "Pause"
        assert state["pause"] == 0.6
        _wait_for_wraps(editor, 1)
        assert wait_for_js_condition(editor.web, countdown, lambda value: True)[0] is None
        wait_for_js_condition(editor.web, countdown, lambda value: value[0] is not None, timeout=5.0)
        _play(editor)  # Pause during the wait takes the number away and nothing plays on
        _state(editor, "paused")
        assert wait_for_js_condition(editor.web, countdown, lambda value: True) == [None, None, True]
        assert abs(graph_state(editor)["cursorMs"] - 0.65 * d) <= 3 * TOLERANCE_MS
    finally:
        _close(editor, parent)


def test_repeat_playback_interactions_replace_clear_and_clamp_region(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.5)
        set_repeat(editor, True)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 100)
        trace_audio(editor)
        shift_drag(editor, 0.6, 0.85)
        _wait_for_wraps(editor, 1)
        heard = played(editor)
        assert min(heard[1:]) >= 0.6 * d - 2 * TOLERANCE_MS  # the first sample may be from before the drag
        assert max(heard) <= 0.85 * d + 3 * TOLERANCE_MS

        plain_drag(editor, 0.7, 0.1)  # held to the selection's start
        clamped = wait_for_graph(editor, lambda s: abs(s["anchorMs"] - 0.6 * d) <= 2)
        assert is_range(clamped["selection"], 0.6 * d, 0.85 * d)
        _state(editor, "playing")

        shift_click(editor, 0.4)
        wait_for_graph(editor, lambda s: s["selection"] is None)
        trace_audio(editor)
        assert min(_wait_for_wraps(editor, 1)) <= 2 * TOLERANCE_MS  # it loops the whole clip now
        assert wait_for_playback(editor, lambda state: state["state"] == "playing")["repeat"] is True
    finally:
        _close(editor, parent)


def _edit_during_selected_repeat(anki_mw, view: tuple[float, float] | None) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    media_dir = Path(anki_mw.col.media.dir())
    try:
        note = editor.note
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        if view:
            run_js(editor.web, f"window.__snappyTest.setViewport(0, {view[0] * d}, {view[1] * d})")
        previous = sound_filename(note.fields[0])
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 150)
        run_js(
            editor.web,
            f"""(() => {{
              document.querySelector({json.dumps(button_selector("volume-up"))}).click();
              const page = window.__snappyTest;
              window.__locked = [page.playback(0).state, page.graph(0).allButtonsDisabled];
            }})()""",
        )
        assert wait_for_js_condition(editor.web, "window.__locked", lambda v: v is not None) == ["stopped", True]
        generated = wait_for_generated_file(note, media_dir, previous)
        redrawn = wait_for_graph(
            editor,
            lambda s: s["sourceFilename"] == generated and not s["allButtonsDisabled"] and s["selection"] is not None,
            timeout=10.0,
        )
        assert is_range(redrawn["selection"], 0, redrawn["durationMs"])  # the edited clip is wholly selected
        assert (redrawn["viewportStartMs"], redrawn["viewportEndMs"]) == (0, redrawn["durationMs"])
        assert wait_for_playback(editor, lambda state: True)["repeat"] is True
    finally:
        _close(editor, parent)


def test_processing_during_selected_repeat_stops_playback_and_redraw_clears_selection(anki_mw) -> None:
    _edit_during_selected_repeat(anki_mw, None)


def test_zoomed_selected_repeat_stops_before_transformation_and_redraws_cleanly(anki_mw) -> None:
    _edit_during_selected_repeat(anki_mw, (0.2, 0.7))


def test_zoomed_selected_playback_pans_to_offscreen_selection_start(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.65)
        run_js(editor.web, f"window.__snappyTest.setViewport(0, {0.7 * d}, {d})")
        wait_for_graph(editor, lambda s: s["cursorVisible"] is False and s["viewportStartMs"] >= 0.7 * d - 1)
        trace_audio(editor)
        _play(editor)
        followed = wait_for_graph(editor, lambda s: s["viewportStartMs"] <= 0.25 * d and s["cursorVisible"])
        assert followed["viewportEndMs"] >= 0.25 * d
        assert is_range(followed["selection"], 0.25 * d, 0.65 * d)
        assert abs(_first_heard(editor) - 0.25 * d) <= 2 * TOLERANCE_MS
    finally:
        _close(editor, parent)


def test_editor_graph_zoom_playback_follow_and_completion_restore_cursor(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.85)
        run_js(editor.web, f"window.__snappyTest.setViewport(0, {0.25 * d}, {0.5 * d})")
        wait_for_graph(editor, lambda s: abs(s["viewportStartMs"] - 0.25 * d) <= 2)
        _play(editor)
        followed = wait_for_graph(editor, lambda s: s["viewportStartMs"] > 0.25 * d + 50)
        assert followed["viewportStartMs"] <= followed["progressMs"] <= followed["viewportEndMs"]
        _state(editor, "stopped")
        finished = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.25 * d) <= 2)
        assert finished["cursorVisible"] is True  # the view came back with it
        assert finished["viewportStartMs"] <= 0.25 * d <= finished["viewportEndMs"]
    finally:
        _close(editor, parent)


@pytest.mark.parametrize("extension", ["m4a", "aac"])
def test_selected_one_shot_playback_warns_without_temporary_segment_when_browser_audio_rejects(
    anki_mw, extension: str
) -> None:
    # Qt WebEngine has no AAC decoder: the real clips are really refused.
    editor, parent, track = open_real_graph_editor(anki_mw, _aac_clip(anki_mw, extension))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.625)
        _play(editor)
        refused = wait_for_js_condition(editor.web, status_js(), lambda text: "AQE-PLAYBACK-002:" in str(text), 5.0)
        assert "AQE-PLAYBACK-002:" in str(refused)
        recover = "document.querySelector('[data-testid=\"sae-convert-to-mp3-0\"]')?.textContent"
        assert wait_for_js_condition(editor.web, recover, lambda text: text is not None) == "Convert to MP3"
        _state(editor, "stopped")
        assert is_range(graph_state(editor)["selection"], 0.25 * d, 0.625 * d)
    finally:
        _close(editor, parent)


def test_aac_full_repeat_stops_with_warning_when_browser_audio_rejects_after_graph(anki_mw) -> None:
    source = _aac_clip(anki_mw, "aac")
    configure(anki_mw, repeat_playback_by_default=True)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        track = click_graph_and_wait(editor)
        assert wait_for_playback(editor, lambda state: True)["repeat"] is True
        _play(editor)
        wait_for_js_condition(editor.web, status_js(), lambda text: "AQE-PLAYBACK-002:" in str(text), 5.0)
        _state(editor, "stopped")
        assert is_range(graph_state(editor)["selection"], 0, track["durationMs"])
    finally:
        _close(editor, parent)


def _aac_clip(anki_mw, extension: str) -> Path:
    if extension == "m4a":
        return real_clip(anki_mw, M4A, "editor_reject.m4a")
    target = Path(anki_mw.col.media.dir()) / "editor_reject.aac"
    ffmpeg_convert(M4A, target, "-c:a", "copy")
    return target


def test_two_audio_fields_keep_region_state_scoped_and_single_active_playback(anki_mw) -> None:
    first, second = real_clip(anki_mw), real_mp3(anki_mw)
    note = basic_audio_note(anki_mw, first.name)
    note.fields[1] = f"[sound:{second.name}]"
    anki_mw.col.update_note(note)
    configure(anki_mw, repeat_playback_by_default=False)
    editor, parent = open_editor(anki_mw, note)
    try:
        d0 = click_graph_and_wait(editor, ord_=0)["durationMs"]
        d1 = click_graph_and_wait(editor, ord_=1)["durationMs"]
        shift_drag(editor, 0.2, 0.6, 0)
        drag_handle(editor, "end", 0.6, 0.75, 0)
        set_repeat(editor, True, 0)
        shift_drag(editor, 0.3, 0.6, 1)
        trusted_click(editor, button_selector("play", 0))
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.2 * d0 + 100, 0)
        trusted_click(editor, button_selector("play", 1))
        _state(editor, "playing", 1)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.3 * d1 + 100, 1)
        _state(editor, "stopped", 0)
        assert run_js_paused(editor, 0) is True
        assert is_range(graph_state(editor, 0)["selection"], 0.2 * d0, 0.75 * d0)
        assert is_range(graph_state(editor, 1)["selection"], 0.3 * d1, 0.6 * d1)
        assert wait_for_playback(editor, lambda state: True, 0)["repeat"] is True
        assert wait_for_playback(editor, lambda state: True, 1)["repeat"] is False
    finally:
        stop_audio(editor, 1)
        _close(editor, parent)


def run_js_paused(editor, ord_: int) -> bool:
    return wait_for_js_condition(editor.web, f"window.__snappyTest.audio({ord_}).paused", lambda v: v is not None)


def test_note_switching_stops_looping_playback_and_clears_stale_selection(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    other = real_mp3(anki_mw)
    try:
        shift_drag(editor, 0.25, 0.65)
        set_repeat(editor, True)
        _play(editor)
        wait_for_graph(editor, lambda s: s["progressMs"] >= 0.25 * d + 100)
        run_js(editor.web, "window.__old = window.__snappyTest.audio(0)")
        editor.set_note(basic_audio_note(anki_mw, other.name), hide=False, focusTo=0)
        source = "document.querySelector('.sae-controls')?.dataset.saeSource"
        wait_for_js_condition(editor.web, source, lambda name: name == other.name, timeout=5.0)
        state = wait_for_playback(editor, lambda state: state["state"] == "stopped")
        assert state["repeat"] is False
        assert wait_for_js_condition(editor.web, "window.__old.paused", lambda paused: paused is not None) is True
        assert graph_state(editor)["hasTrack"] is False
        second = click_graph_and_wait(editor, lambda s: s["sourceFilename"] == other.name)
        assert is_range(second["selection"], 0, second["durationMs"])
    finally:
        _close(editor, parent)


def test_repeat_default_config_initializes_editor_controls_and_selected_loop(anki_mw) -> None:
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=True)
    editor, parent = open_editor(anki_mw, note)
    try:
        d = click_graph_and_wait(editor)["durationMs"]
        assert wait_for_playback(editor, lambda state: True)["repeat"] is True
        shift_drag(editor, 0.25, 0.5)
        trace_audio(editor)
        _play(editor)
        assert all(abs(at - 0.25 * d) <= 2 * TOLERANCE_MS for at in wraps(_wait_for_wraps(editor, 1)))
        _state(editor, "playing")
    finally:
        _close(editor, parent)
    configure(anki_mw, repeat_playback_by_default=False)
    editor, parent = open_editor(anki_mw, note)
    try:
        assert wait_for_playback(editor, lambda state: True)["repeat"] is False
    finally:
        _close(editor, parent)


def test_hidden_full_repeat_resume_loops_from_beginning_without_graph(anki_mw) -> None:
    configure(anki_mw, repeat_playback_by_default=False)
    source = real_clip(anki_mw)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        set_repeat(editor, True)
        _play(editor)
        wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 800, timeout=5.0)
        _play(editor)
        _state(editor, "paused")
        paused = wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms >= 0)
        trace_audio(editor)
        _play(editor)
        _state(editor, "playing")
        assert _first_heard(editor) >= paused
        assert all(at <= 2 * TOLERANCE_MS for at in wraps(_wait_for_wraps(editor, 1)))
        assert graph_state(editor)["hasTrack"] is False
    finally:
        _close(editor, parent)


def test_hidden_default_repeat_ended_replays_browser_audio_with_stale_field_state(anki_mw) -> None:
    # The original kept a duration in its field state that could go stale; v2 has none, and must simply loop.
    configure(anki_mw, repeat_playback_by_default=True, repeat_pause_seconds=0.0)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, real_clip(anki_mw).name))
    try:
        trace_audio(editor)
        _play(editor)
        assert all(at <= 2 * TOLERANCE_MS for at in wraps(_wait_for_wraps(editor, 2)))
        _state(editor, "playing")
    finally:
        _close(editor, parent)
