"""The graph area's own controls: an inline Play, Speaker's voice and Connect holes (F-GRA-03).

Ported from the original's e2e/test_editor_graph_area_controls_workflow.py.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.cursor_helpers import open_real_graph_editor, real_mp3
from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_track
from tests.e2e.helpers import generate_tone, run_js, trusted_pointer_to_selector, wait_for_js_condition
from tests.e2e.playback_helpers import configure


def _set_control(editor, testid: str, value: str, event: str) -> None:
    run_js(
        editor.web,
        f"""(() => {{
          const node = document.querySelector('[data-testid="{testid}"]');
          node.value = {value!r};
          node.dispatchEvent(new Event('{event}', {{ bubbles: true }}));
        }})()""",
    )


def test_graph_area_settings_redraw_active_graph(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_graph_area_settings_source.wav"
    generate_tone(source, 0.9)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, graph_connect_short_dropouts_ms=0, graph_voice_range="general")

    editor, parent = open_editor(anki_mw, note)
    try:
        first = click_graph_and_wait(
            editor, lambda state: state["sourceFilename"] == source.name and state["pitchPaths"] > 0
        )
        assert first["settings"]["voice_range"] == "general"
        assert first["settings"]["connect_short_dropouts_ms"] == 0

        _set_control(editor, "sae-graph-voice-range-0", "child", "change")
        child = wait_for_track(
            editor,
            lambda state: (
                state["settings"]["voice_range"] == "child"
                and state["analyses"] > first["analyses"]
                and state["sourceFilename"] == source.name
            ),
        )

        _set_control(editor, "sae-graph-connect-dropouts-0", "90", "input")
        bridged = wait_for_track(
            editor,
            lambda state: (
                state["settings"]["connect_short_dropouts_ms"] == 90
                and state["analyses"] > child["analyses"]
                and state["sourceFilename"] == source.name
            ),
        )
        assert bridged["settings"]["voice_range"] == "child"
    finally:
        editor.set_note(None)
        parent.close()


RAIL_JS = """(() => {
  const rail = document.querySelector('[data-testid="sae-graph-action-rail-0"]');
  if (!rail) return null;
  const record = !!document.querySelector('[data-testid="sae-graph-record-0"]');
  return { buttons: rail.querySelectorAll('button').length, record };
})()"""


def test_graph_area_action_rail_stays_play_only_with_recording_configured(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_graph_rail_source.wav"
    generate_tone(source, 0.6)
    note = basic_audio_note(anki_mw, source.name)

    for visible in (None, ["aqe:play", "aqe:analyze", "aqe:record-voice"]):
        if visible is not None:
            configure(anki_mw, visible_editor_buttons=visible)
        editor, parent = open_editor(anki_mw, note)
        try:
            click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
            rail = wait_for_js_condition(editor.web, RAIL_JS, lambda value: value is not None, timeout=5.0)
            assert rail == {"buttons": 1, "record": False}
        finally:
            editor.set_note(None)
            parent.close()


def test_a_real_click_focuses_the_graph_without_a_focus_ring(anki_mw) -> None:
    """Its keys work after a click; the ring is for the keyboard (the original showed none after a click)."""
    editor, parent, _track = open_real_graph_editor(anki_mw, real_mp3(anki_mw))
    try:
        trusted_pointer_to_selector(editor.web, ".sae-graph-plot", click=True)
        focus = """
        (() => {
          const plot = document.querySelector('.sae-graph-plot');
          return [document.activeElement === plot, getComputedStyle(plot).outlineStyle];
        })()
        """
        wait_for_js_condition(editor.web, focus, lambda state: state == [True, "none"], timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()
