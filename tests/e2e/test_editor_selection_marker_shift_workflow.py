"""The buttons that move the selection's edges from marker to marker, and the marker strip (F-GRA-07, F-CHO-01).

Ported from the original's e2e/test_editor_selection_marker_shift_workflow.py. The first 2 s of real
speech, as long as the tone there: the default markers lie at 0, 500, 1000 and 1500 ms.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.cursor_helpers import (
    SPEECH,
    audio_ms_js,
    ffmpeg_convert,
    open_real_graph_editor,
    shift_drag,
    wait_for_graph,
)
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import click_selector, run_js, trusted_pointer_to_selector, wait_for_js_condition
from tests.e2e.playback_helpers import trusted_click, wait_for_playback

STRIP = '[data-testid="sae-marker-strip-0"]'


def _open(anki_mw, name: str):
    source = Path(anki_mw.col.media.dir()) / name
    ffmpeg_convert(SPEECH, source, "-af", "asetpts=N/SR/TB,atrim=end=2")
    return open_real_graph_editor(anki_mw, source, selection_marker_shift_buttons_enabled=True)


def _selector(edge: str, direction: str) -> str:
    return f'[data-testid="sae-selection-shift-{edge}-{direction}-0"]'


def _button(editor, edge: str, direction: str, **wanted: object) -> dict:
    """The button once it is as ``wanted``: whether it is on screen, can be used, and its tooltip."""
    js = f"""
    (() => {{
      const button = document.querySelector({json.dumps(_selector(edge, direction))});
      return button && {{
        disabled: button.disabled || button.getAttribute('aria-disabled') === 'true',
        shown: button.offsetWidth > 0,
        tooltip: button.title,
      }};
    }})()
    """
    return wait_for_js_condition(
        editor.web, js, lambda s: s is not None and all(s[key] == value for key, value in wanted.items()), timeout=5.0
    )


def _click_marker(editor, ratio: float, *, expected_count: int) -> list[int]:
    """Press the strip at ``ratio`` of the plot's drawn width; the markers it then has."""
    run_js(
        editor.web,
        f"""
        (() => {{
          const strip = document.querySelector({json.dumps(STRIP)}), rect = strip.getBoundingClientRect();
          const clientX = rect.left + rect.width * {ratio}, clientY = rect.top + 8;
          const at = {{ bubbles: true, cancelable: true, clientX, clientY }};
          strip.dispatchEvent(new PointerEvent('pointerdown', at));
          window.dispatchEvent(new PointerEvent('pointerup', at));
        }})()
        """,
    )
    return wait_for_graph(editor, lambda state: len(state["markersMs"]) == expected_count)["markersMs"]


def _wait_selection(editor, start_ms: float, end_ms: float) -> dict:
    return wait_for_graph(
        editor,
        lambda s: (
            s["selection"] is not None
            and abs(s["selection"]["startMs"] - start_ms) <= 8
            and abs(s["selection"]["endMs"] - end_ms) <= 8
        ),
    )


def test_selection_marker_shift_buttons_track_marker_changes_and_hide_inner_pair(anki_mw) -> None:
    crosses = "That marker would cross the other selection edge."
    editor, parent, track = _open(anki_mw, "editor_selection_marker_shift_markers.wav")
    try:
        assert track["markersMs"] == [0, 500, 1000, 1500]
        shift_drag(editor, 0.0, 0.25)
        _wait_selection(editor, 0, 500)
        assert crosses in _button(editor, "end", "previous", shown=True, disabled=True)["tooltip"]

        _click_marker(editor, 0.125, expected_count=5)
        enabled = _button(editor, "end", "previous", disabled=False)
        assert enabled["tooltip"] == "Move selection end to previous marker"
        _click_marker(editor, 0.125, expected_count=4)
        assert crosses in _button(editor, "end", "previous", disabled=True)["tooltip"]

        markers = _click_marker(editor, 0.4, expected_count=5)
        [inserted] = set(markers) - {0, 500, 1000, 1500}
        shift_drag(editor, inserted / track["durationMs"], 1000 / track["durationMs"])
        _wait_selection(editor, inserted, 1000)
        _button(editor, "start", "next", shown=True)

        # A narrow selection has room for the outer two only.
        shift_drag(editor, 0.4, 0.43)
        for edge, direction, shown in (
            ("start", "previous", True),
            ("start", "next", False),
            ("end", "previous", False),
            ("end", "next", True),
        ):
            _button(editor, edge, direction, shown=shown)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_marker_shift_click_moves_edge_and_keeps_html_playback_running(anki_mw) -> None:
    editor, parent, _track = _open(anki_mw, "editor_selection_marker_shift_playback.wav")
    try:
        shift_drag(editor, 0.0, 0.5)
        _wait_selection(editor, 0, 1000)
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        click_selector(editor.web, _selector("end", "next"), timeout=5.0)
        shifted = _wait_selection(editor, 0, 1500)
        assert shifted["anchorMs"] == 0
        # It plays on, past the end the selection had before.
        wait_for_js_condition(editor.web, audio_ms_js(), lambda ms: ms > 1100, timeout=5.0)
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        _button(editor, "end", "next", disabled=True)
    finally:
        editor.set_note(None)
        parent.close()


def test_a_real_click_reaches_the_strip_and_the_buttons(anki_mw) -> None:
    """Neither lies under the plot's other parts: the cursor's flag, the selection's handles, its toolbar."""
    editor, parent, _track = _open(anki_mw, "editor_selection_marker_shift_click.wav")
    try:
        trusted_pointer_to_selector(editor.web, STRIP, click=True)
        wait_for_graph(editor, lambda state: state["markersMs"] == [0, 500, 1500])
        shift_drag(editor, 0.25, 0.6)
        _wait_selection(editor, 500, 1200)
        for edge, direction, start, end in (
            ("end", "next", 500, 1500),
            ("end", "previous", 500, 1500),  # 500 is the other edge: it stays
            ("start", "previous", 0, 1500),
            ("start", "next", 500, 1500),
        ):
            selector = _selector(edge, direction)
            if _button(editor, edge, direction, shown=True)["disabled"]:
                continue
            trusted_pointer_to_selector(editor.web, selector, click=True)
            _wait_selection(editor, start, end)
    finally:
        editor.set_note(None)
        parent.close()
