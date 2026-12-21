"""Selecting a region of the graph with the pointer (F-GRA-05, F-GRA-06).

Ported from the original's e2e/test_editor_region_loop_workflow.py and the selection scenarios of
test_editor_region_loop_graph_selection_workflow.py and test_editor_region_resize_workflow.py. They draw the graph
of real speech (``forvo_Vertrag.ogg``) and work it with pointer events at ratios of the plot, as the originals did.
"""

from __future__ import annotations

from tests.e2e.cursor_helpers import (
    TOLERANCE_MS,
    drag_handle,
    is_range,
    open_real_graph_editor,
    plain_drag,
    pointer,
    real_clip,
    selection_pointer,
    shift_click,
    shift_drag,
    wait_for_graph,
)
from tests.e2e.helpers import run_js


def _close(editor, parent) -> None:
    editor.set_note(None)
    parent.close()


def test_graph_render_selects_full_region_and_outside_click_expands_boundaries(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    duration = track["durationMs"]
    try:
        initial = wait_for_graph(editor, lambda s: s["selection"] is not None)
        assert is_range(initial["selection"], 0, duration)
        assert initial["startHandleVisible"] and initial["endHandleVisible"]

        shift_drag(editor, 0.25, 0.625)
        selected = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * duration, 0.625 * duration))
        assert abs(selected["cursorMs"] - 0.25 * duration) <= 2

        plain_drag(editor, 0.75, 0.75)  # a click outside the selection grows it to there
        right = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * duration, 0.75 * duration))
        assert abs(right["cursorMs"] - 0.75 * duration) <= 2

        plain_drag(editor, 0.125, 0.125)
        left = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.125 * duration, 0.75 * duration))
        assert abs(left["cursorMs"] - 0.125 * duration) <= 2
    finally:
        _close(editor, parent)


def test_region_selection_gestures_create_replace_clamp_and_preserve_normal_cursor(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        pointer(editor, "down", 0.25, shift=True)  # a Shift press alone changes nothing
        pressed = wait_for_graph(editor, lambda s: True)
        assert is_range(pressed["selection"], 0, d) and pressed["draft"] is None

        pointer(editor, "move", 0.625, shift=True)
        draft = wait_for_graph(editor, lambda s: is_range(s["draft"], 0.25 * d, 0.625 * d))
        assert is_range(draft["selection"], 0, d)  # the selection stands until the gesture ends
        pointer(editor, "move", 0.75, shift=True)
        wait_for_graph(editor, lambda s: is_range(s["draft"], 0.25 * d, 0.75 * d))
        pointer(editor, "move", 0.625, shift=True)
        pointer(editor, "up", 0.625, shift=True)
        committed = wait_for_graph(
            editor, lambda s: s["draft"] is None and is_range(s["selection"], 0.25 * d, 0.625 * d)
        )
        assert abs(committed["cursorMs"] - 0.25 * d) <= 2  # the cursor goes to the selection's start

        shift_drag(editor, 0.8, 0.3)  # backwards, and it replaces the selection
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.3 * d, 0.8 * d))

        pointer(editor, "down", 0.5, shift=True)
        pointer(editor, "move", 0.9, shift=True)
        wait_for_graph(editor, lambda s: is_range(s["draft"], 0.5 * d, 0.9 * d))
        pointer(editor, "cancel", 0.9, shift=True)  # a cancelled gesture leaves the selection alone
        canceled = wait_for_graph(editor, lambda s: s["draft"] is None)
        assert is_range(canceled["selection"], 0.3 * d, 0.8 * d)

        pointer(editor, "down", 0.5, shift=True)  # Escape cancels as well
        pointer(editor, "move", 0.7, shift=True)
        wait_for_graph(editor, lambda s: s["draft"] is not None)
        run_js(editor.web, "window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        wait_for_graph(editor, lambda s: s["draft"] is None and is_range(s["selection"], 0.3 * d, 0.8 * d))
        pointer(editor, "up", 0.7, shift=True)

        plain_drag(editor, 0.1, 0.5)  # a plain drag scrubs the cursor, held inside the selection
        scrubbed = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.5 * d) <= 2)
        assert is_range(scrubbed["selection"], 0.3 * d, 0.8 * d)
        plain_drag(editor, 0.9, 0.6)
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.6 * d) <= 2)

        shift_drag(editor, -0.25, 1.25)  # the selection stays inside the clip
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0, d))

        shift_click(editor, 0.4)  # a Shift-click clears it
        wait_for_graph(editor, lambda s: s["selection"] is None and not s["startHandleVisible"])
    finally:
        _close(editor, parent)


def test_timecode_flag_updates_while_dragging_left_selection_handle(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.75)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.75 * d))

        selection_pointer(editor, "down", 0.25, "start")
        pointer(editor, "move", 0.4)
        draft = wait_for_graph(
            editor, lambda s: is_range(s["draft"], 0.4 * d, 0.75 * d) and abs(s["cursorMs"] - 0.4 * d) <= TOLERANCE_MS
        )
        assert is_range(draft["selection"], 0.25 * d, 0.75 * d)
        assert draft["cursorVisible"] and " Hz" in draft["flag"]  # the flag shows the edge's time and pitch

        pointer(editor, "up", 0.4)
        committed = wait_for_graph(editor, lambda s: s["draft"] is None and is_range(s["selection"], 0.4 * d, 0.75 * d))
        assert abs(committed["cursorMs"] - 0.4 * d) <= 2
    finally:
        _close(editor, parent)


def test_resize_handles_update_stopped_selection_and_preserve_graph_gestures(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.625)
        selected = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.625 * d))
        assert selected["startHandleVisible"] and selected["endHandleVisible"]

        drag_handle(editor, "end", 0.625, 0.75)
        resized_end = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.75 * d))
        assert abs(resized_end["cursorMs"] - 0.25 * d) <= 2

        drag_handle(editor, "start", 0.25, 0.125)
        wait_for_graph(
            editor, lambda s: is_range(s["selection"], 0.125 * d, 0.75 * d) and abs(s["cursorMs"] - 0.125 * d) <= 2
        )

        plain_drag(editor, 0.425, 0.9)  # scrubbing is held inside the selection
        scrubbed = wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 0.75 * d) <= 2)
        assert is_range(scrubbed["selection"], 0.125 * d, 0.75 * d)

        shift_drag(editor, 0.1, 0.3)
        replaced = wait_for_graph(editor, lambda s: is_range(s["selection"], 0.1 * d, 0.3 * d))
        assert abs(replaced["cursorMs"] - 0.1 * d) <= 2
        assert replaced["startHandleVisible"] and replaced["endHandleVisible"]
    finally:
        _close(editor, parent)


def _set_view(editor, start_ms: float, end_ms: float) -> None:
    run_js(editor.web, f"window.__snappyTest.setViewport(0, {start_ms}, {end_ms})")


def test_editor_graph_zoom_to_selection_fits_active_region(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        zoom = '[data-testid="sae-zoom-selection-0"]'
        disabled = wait_for_graph(editor, lambda s: True)  # the whole clip is selected first: nothing to zoom to
        assert is_range(disabled["selection"], 0, d)
        run_js(
            editor.web,
            f"document.querySelector('{zoom}').getAttribute('aria-disabled') === 'true' || (() => {{ throw 1 }})()",
        )

        shift_drag(editor, 0.25, 0.75)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.75 * d))
        run_js(editor.web, f"document.querySelector('{zoom}').click()")
        zoomed = wait_for_graph(
            editor,
            lambda s: s["viewportStartMs"] <= 0.25 * d and s["viewportEndMs"] >= 0.75 * d and s["viewportEndMs"] < d,
        )
        assert zoomed["selection"] is not None
    finally:
        _close(editor, parent)


def test_editor_graph_zoom_selection_handles_follow_true_visible_edges(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    d = track["durationMs"]
    try:
        shift_drag(editor, 0.25, 0.75)
        wait_for_graph(editor, lambda s: is_range(s["selection"], 0.25 * d, 0.75 * d))

        _set_view(editor, 0, 0.5 * d)  # only the selection's start is in view
        left = wait_for_graph(editor, lambda s: s["startHandleVisible"] and not s["endHandleVisible"])
        assert left["viewportEndMs"] == round(0.5 * d) or abs(left["viewportEndMs"] - 0.5 * d) <= 1

        drag_handle(editor, "start", 0.5, 0.25)  # the start moves to a quarter of the view, the cursor with it
        wait_for_graph(
            editor,
            lambda s: is_range(s["selection"], 0.125 * d, 0.75 * d) and abs(s["cursorMs"] - 0.125 * d) <= 2,
        )

        _set_view(editor, 0.5 * d, d)  # only its end
        right = wait_for_graph(editor, lambda s: not s["startHandleVisible"] and s["endHandleVisible"])
        assert right["flag"] is not None
        drag_handle(editor, "end", 0.5, 0.75)  # the view's middle is 0.75 of the clip; its 3/4 point is 0.875
        wait_for_graph(
            editor, lambda s: is_range(s["selection"], 0.125 * d, 0.875 * d) and abs(s["cursorMs"] - 0.125 * d) <= 2
        )
    finally:
        _close(editor, parent)
