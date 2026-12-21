"""The graph's zoom: the first view, zoom in and out, the scroller and Fit (F-GRA-04).

Ported from the original's e2e/test_editor_graph_zoom_basic_workflow.py; the viewport is read from
``__snappyTest.graph`` (viewportStartMs, viewportEndMs).
"""

from __future__ import annotations

from tests.e2e.graph_helpers import graph_js, wait_for_graph_state
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.zoom_helpers import open_zoom_graph_editor, scroll_to, zoom_in_at_middle


def _whole_clip(state) -> bool:
    return state["viewportStartMs"] == 0 and state["viewportEndMs"] == state["durationMs"]


def test_editor_graph_short_clip_initial_viewport_fits_whole_clip(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_short_canonical.wav", 0.5)
    try:
        state = wait_for_graph_state(editor, _whole_clip, timeout=5.0)
        assert state["durationMs"] <= 700
    finally:
        editor.set_note(None)
        parent.close()


def test_editor_graph_long_clip_initial_viewport_fits_whole_clip(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_long_canonical.wav", 4.0)
    try:
        state = wait_for_graph_state(editor, _whole_clip, timeout=5.0)
        assert state["durationMs"] > 3000
    finally:
        editor.set_note(None)
        parent.close()


def test_editor_graph_zoom_in_narrows_viewport_around_cursor(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_in_cursor.wav")
    try:
        zoom_in_at_middle(editor)
        zoomed = wait_for_graph_state(
            editor,
            lambda state: state["viewportStartMs"] > 0 and state["viewportEndMs"] < state["durationMs"],
            timeout=5.0,
        )
        middle = zoomed["durationMs"] / 2
        assert zoomed["viewportStartMs"] < middle < zoomed["viewportEndMs"]
        assert abs((middle - zoomed["viewportStartMs"]) - (zoomed["viewportEndMs"] - middle)) <= 1
    finally:
        editor.set_note(None)
        parent.close()


def test_editor_graph_zoom_scroll_to_end_snaps_viewport(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_scroll_end.wav")
    try:
        zoom_in_at_middle(editor)
        scrolled = wait_for_js_condition(
            editor.web,
            scroll_to("end"),
            lambda value: value is not None and value["viewportEndMs"] == value["durationMs"],
            timeout=5.0,
        )
        assert scrolled["viewportStartMs"] > 0
    finally:
        editor.set_note(None)
        parent.close()


def test_editor_graph_zoom_fit_restores_full_viewport(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_fit.wav")
    try:
        zoom_in_at_middle(editor)
        wait_for_graph_state(editor, lambda state: state["viewportStartMs"] > 0, timeout=5.0)
        run_js(editor.web, "document.querySelector('[data-testid=\"sae-zoom-fit-0\"]').click()")
        fit = wait_for_graph_state(editor, _whole_clip, timeout=5.0)
        assert fit["viewportStartMs"] == 0
    finally:
        editor.set_note(None)
        parent.close()


# Not in the original: the wheel and the keys, in the real page (a wheel listener that cannot cancel the scroll
# would only show here).
WHEEL_AND_KEYS_JS = """(() => {
  const plot = document.querySelector('.sae-graph-plot');
  const rect = plot.getBoundingClientRect();
  const wheel = (init) => {
    const clientX = rect.left + rect.width / 2;
    const event = new WheelEvent('wheel', { bubbles: true, cancelable: true, clientX, ...init });
    plot.dispatchEvent(event);
    return event.defaultPrevented;
  };
  const key = (name) => {
    const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
    plot.dispatchEvent(event);
    return event.defaultPrevented;
  };
  return {
    plain: wheel({ deltaY: -100 }),
    zoom: wheel({ ctrlKey: true, deltaY: -100 }),
    key: key('+'),
    other: key('x'),
  };
})()"""


def test_editor_graph_wheel_zooms_with_ctrl_and_keys_zoom_in_the_real_page(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_wheel.wav")
    try:
        cancelled = wait_for_js_condition(editor.web, WHEEL_AND_KEYS_JS, lambda value: value is not None, timeout=5.0)
        assert cancelled == {"plain": False, "zoom": True, "key": True, "other": False}
        zoomed = wait_for_js_condition(
            editor.web, graph_js(), lambda state: state["viewportEndMs"] - state["viewportStartMs"] < 3000, timeout=5.0
        )
        assert zoomed["viewportStartMs"] > 0
    finally:
        editor.set_note(None)
        parent.close()
