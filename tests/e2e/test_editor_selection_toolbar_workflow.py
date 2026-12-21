"""The small toolbar at the end of the graph's selection (F-TB-18).

Ported from the original's e2e/test_editor_selection_toolbar_workflow.py, on a real recording.
"""

from __future__ import annotations

import json

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.cursor_helpers import is_range, open_real_graph_editor, real_mp3, shift_drag
from tests.e2e.editor_helpers import button_selector, click_and_wait_for_new_file, wait_for_generated_file
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import click_selector, trusted_pointer_to_selector, wait_for_js_condition
from tests.e2e.playback_helpers import trusted_click
from tests.media_oracles import probe_audio

BAR = '[data-testid="sae-selection-toolbar-0"]'
PLAY = f'{BAR} [data-sae-command="play"]'
# Whether the toolbar and its delete buttons are really on screen; its right edge from the selection's end.
STATE = """
(() => {
  const seen = (selector) => (document.querySelector(selector)?.offsetWidth ?? 0) > 0;
  const bar = document.querySelector('%s'), band = document.querySelector('[data-testid="sae-graph-selection-0"]');
  return bar && band && {
    shown: seen('%s'), region: seen('%s'), rest: seen('%s'),
    rightDelta: bar.getBoundingClientRect().right - band.getBoundingClientRect().right,
    preview: document.querySelector('.sae-graph-plot').dataset.preview ?? 'none',
  };
})()
""" % (BAR, BAR, button_selector("delete-selection"), button_selector("delete-rest"))  # noqa: UP031


def _wait(editor, **wanted: object) -> dict:
    return wait_for_js_condition(
        editor.web,
        STATE,
        lambda s: s is not None and all(s[key] == value for key, value in wanted.items()),
        timeout=5.0,
    )


def test_selection_toolbar_appears_and_remains_visible(anki_mw) -> None:
    source = real_mp3(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    try:
        for start, end in ((0.25, 0.625), (0.3, 0.7)):
            shift_drag(editor, start, end)
            state = _wait(editor, shown=True, region=True, rest=True)
            assert 0 <= state["rightDelta"] <= 12
        name = click_and_wait_for_new_file(editor, editor.note, source.parent, "faster", source.name)
        wait_for_track(editor, lambda s: s["sourceFilename"] == name)
        shift_drag(editor, 0.25, 0.5)
        _wait(editor, shown=True, region=True, rest=True)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_toolbar_stays_inside_the_graph_for_a_selection_at_its_start(anki_mw) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_mp3(anki_mw))
    try:
        shift_drag(editor, 0.0, 0.04)
        _wait(editor, shown=True, region=True, rest=True)
        inside = (
            f"document.querySelector({json.dumps(BAR)}).getBoundingClientRect().left"
            " >= document.querySelector('.sae-graph-plot').getBoundingClientRect().left"
        )
        wait_for_js_condition(editor.web, inside, lambda value: value is True, timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_toolbar_delete_hover_previews_clear_and_switch(anki_mw) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_mp3(anki_mw))
    try:
        shift_drag(editor, 0.2, 0.6)
        _wait(editor, shown=True)
        for target, preview in (
            (button_selector("delete-selection"), "region"),
            (PLAY, "none"),
            (button_selector("delete-rest"), "rest"),
        ):
            trusted_pointer_to_selector(editor.web, target, click=False)
            _wait(editor, preview=preview)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_toolbar_play_pause_uses_selected_html_audio(anki_mw) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_mp3(anki_mw))
    label = f"document.querySelector({json.dumps(PLAY)}).getAttribute('aria-label')"
    audio = "(a => a && { ms: a.currentTime * 1000, paused: a.paused })(__snappyTest.audio(0))"
    try:
        shift_drag(editor, 0.2, 0.95)
        _wait(editor, shown=True)
        trusted_click(editor, PLAY)
        wait_for_js_condition(editor.web, label, lambda value: value == "Pause", timeout=5.0)
        start = 0.2 * track["durationMs"]
        wait_for_js_condition(
            editor.web, audio, lambda a: a is not None and not a["paused"] and a["ms"] >= start - 75, timeout=5.0
        )
        trusted_click(editor, PLAY)
        wait_for_js_condition(editor.web, label, lambda value: value == "Play", timeout=5.0)
        wait_for_js_condition(editor.web, audio, lambda a: a["paused"], timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_toolbar_delete_rest_keeps_selected_audio(anki_mw) -> None:
    source = real_mp3(anki_mw)
    original_bytes = source.read_bytes()
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        shift_drag(editor, 0.25, 0.625)
        _wait(editor, shown=True, rest=True)
        click_selector(editor.web, button_selector("delete-rest"), timeout=5.0)
        name = wait_for_generated_file(editor.note, source.parent, source.name)
        wait_for_track(editor, lambda s: s["sourceFilename"] == name and is_range(s["selection"], 0, s["durationMs"]))
        _wait(editor, shown=True, region=False, rest=False)  # all of the new file is selected
        duration_ms = probe_audio(ffmpeg_tool("ffprobe"), source.parent / name).duration_s * 1000
        assert abs(duration_ms - 0.375 * track["durationMs"]) < 60
        assert source.read_bytes() == original_bytes
        shift_drag(editor, 0.1, 0.8)
        _wait(editor, shown=True, region=True, rest=True)
    finally:
        editor.set_note(None)
        parent.close()


def test_selection_toolbar_shows_for_whole_clip_selection(anki_mw) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_mp3(anki_mw))
    try:
        _wait(editor, shown=True, region=False, rest=False)
        shift_drag(editor, 0.2, 0.6)
        _wait(editor, shown=True, region=True, rest=True)
        shift_drag(editor, 0.0, 1.0)
        _wait(editor, shown=True, region=False, rest=False)
    finally:
        editor.set_note(None)
        parent.close()
