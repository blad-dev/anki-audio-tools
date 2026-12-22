"""The marker strip and the Markers panel (F-CHO-01..03).

Ported from the original's e2e/test_editor_chorusing_markers_workflow.py.
"""

from __future__ import annotations

import json

from tests.e2e.cursor_helpers import pointer, wait_for_graph
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.marker_helpers import MARKERS, STRIP, click_marker, open_marker_editor, step


def test_chorusing_marker_row_is_immediately_editable_after_graph_shows(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_immediate_markers.wav")
    try:
        # The default config: Back and Forward are in the toolbar, the shift buttons are off.
        wait_for_graph(editor, lambda state: state["markersMs"] == MARKERS)
        page = wait_for_js_condition(
            editor.web,
            f"""
            (() => {{
              const strip = document.querySelector({json.dumps(STRIP)}), panel = document.querySelector('.sae-panel');
              if (!strip || !panel) return null;
              const style = getComputedStyle(panel);
              return {{
                stripShown: strip.offsetWidth > 0,
                shiftButtons: document.querySelectorAll('.sae-shift').length,
                ariaLabel: panel.getAttribute('aria-label'),
                role: panel.getAttribute('role'),
                label: panel.firstElementChild.textContent,
                borderRadius: style.borderRadius,
                borderTopWidth: style.borderTopWidth,
                commands: Array.from(panel.querySelectorAll('[data-sae-command]'), (node) => node.dataset.saeCommand),
              }};
            }})()
            """,
            lambda value: value is not None and value["stripShown"],
        )
        assert page == {
            "stripShown": True,
            "shiftButtons": 0,
            "ariaLabel": "Markers",
            "role": "group",
            "label": "Markers",
            "borderRadius": "9px",
            "borderTopWidth": "0px",
            "commands": ["chorusing-back", "chorusing-forward"],
        }
        assert click_marker(editor, 0.625, expected_count=5) == [0, 500, 1000, 1250, 1500]
        whole = wait_for_graph(editor, lambda state: True)["selection"]
        assert whole == {"startMs": 0, "endMs": 2000}
        assert step(editor, "back", 1500)["markersMs"] == [0, 500, 1000, 1250, 1500]
    finally:
        editor.set_note(None)
        parent.close()


def test_chorusing_marker_placement_uses_zoomed_viewport(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_zoomed_marker.wav")
    try:
        run_js(editor.web, "window.__snappyTest.setViewport(0, 400, 1600)")
        wait_for_graph(editor, lambda s: (s["viewportStartMs"], s["viewportEndMs"]) == (400, 1600))
        markers = click_marker(editor, 0.4, expected_count=5)
        assert markers[:2] + markers[3:] == MARKERS
        assert abs(markers[2] - 880) <= 5
    finally:
        editor.set_note(None)
        parent.close()


def test_chorusing_marker_rail_does_not_steal_top_of_graph_cursor_drag(anki_mw) -> None:
    editor, parent = open_marker_editor(anki_mw, "editor_chorusing_top_drag.wav")
    try:
        # 4 px under the strip, the plot itself is what a pointer reaches.
        under = f"""
        (() => {{
          const rect = document.querySelector({json.dumps(STRIP)}).getBoundingClientRect();
          const node = document.elementFromPoint(rect.left + rect.width / 4, rect.bottom + 4);
          return !!node?.closest('.sae-graph-plot') && !node.closest('.sae-marker-strip');
        }})()
        """
        wait_for_js_condition(editor.web, under, lambda value: value is True)
        for kind, ratio in (("down", 0.25), ("move", 0.6), ("up", 0.6)):
            pointer(editor, kind, ratio)
        wait_for_graph(editor, lambda s: abs(s["cursorMs"] - 1200) <= 75 and s["markersMs"] == MARKERS)
    finally:
        editor.set_note(None)
        parent.close()
