"""The graph's zoom with the cursor (F-GRA-04).

Ported from the original's e2e/test_editor_graph_zoom_advanced_workflow.py. Its two selection scenarios are in
test_editor_region_loop_workflow.py; the one that follows playback with a region comes with region playback (slice 5c).
"""

from __future__ import annotations

from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.zoom_helpers import open_zoom_graph_editor, scroll_to

# The cursor's x against the plot's middle, in the page's own pixels.
CURSOR_AT_MIDDLE_JS = """(() => {
  const state = window.__snappyTest.graph(0);
  const cursor = document.querySelector('.sae-graph-cursor').getBoundingClientRect();
  return { ...state, cursorX: cursor.left + cursor.width / 2, centerX: state.plot.left + state.plot.width / 2 };
})()"""


def test_editor_graph_zoom_scroll_hides_and_restores_stopped_cursor(anki_mw) -> None:
    editor, parent, _track = open_zoom_graph_editor(anki_mw, "editor_graph_zoom_cursor_scroll.wav")
    try:
        run_js(
            editor.web,
            """(() => {
              const state = window.__snappyTest.graph(0);
              window.__snappyTest.setViewport(0, 0, state.durationMs / 2);
              window.__snappyTest.setCursor(0, state.durationMs / 4);
            })()""",
        )
        visible = wait_for_js_condition(
            editor.web,
            CURSOR_AT_MIDDLE_JS,
            lambda value: (
                value["cursorMs"] == 1000
                and value["cursorVisible"] is True
                and value["viewportStartMs"] == 0
                and value["viewportEndMs"] == 2000
            ),
            timeout=5.0,
        )
        assert abs(visible["cursorX"] - visible["centerX"]) <= 2

        hidden = wait_for_js_condition(
            editor.web,
            scroll_to("end"),
            lambda value: (
                value is not None
                and value["cursorMs"] == 1000
                and value["cursorVisible"] is False
                and value["viewportStartMs"] > 0
            ),
            timeout=5.0,
        )
        assert hidden["viewportEndMs"] == hidden["durationMs"]

        wait_for_js_condition(editor.web, scroll_to("start"), lambda value: value is not None, timeout=5.0)
        restored = wait_for_js_condition(
            editor.web,
            CURSOR_AT_MIDDLE_JS,
            lambda value: (
                value["cursorMs"] == 1000 and value["cursorVisible"] is True and value["viewportStartMs"] == 0
            ),
            timeout=5.0,
        )
        assert abs(restored["cursorX"] - restored["centerX"]) <= 2
    finally:
        editor.set_note(None)
        parent.close()
