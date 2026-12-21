"""The inline graph: what it draws, dark mode, long clips, redraw after an edit, note switch (F-GRA-01, F-GRA-08).

Ported from the original's e2e/test_editor_graph_visualizer_workflow.py. The original drew an SVG and an HTML
cursor; v2 draws on a Canvas (SPEC §5.3), so the checks read what the page drew from ``__snappyTest.graph``.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QApplication

from tests.e2e.editor_helpers import basic_audio_note, click_and_wait_for_new_file, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_graph_state, wait_for_track
from tests.e2e.helpers import generate_tone


def test_visualizer_renders_pitch_intensity_paths_and_cursor(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_visualizer_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        initial = wait_for_graph_state(editor, lambda state: True)
        assert initial["active"] is False
        assert initial["hidden"] is True
        assert initial["graphButtonLabel"] == "Graph"

        track = click_graph_and_wait(
            editor, lambda state: state["sourceFilename"] == source.name and state["pitchPaths"] > 0
        )

        assert track["intensityPoints"] > 0
        assert track["cursorVisible"] is True
        assert track["flag"].startswith("0 ms / ")
        assert track["graphButtonLabel"] == "Redraw"
        assert any(label.endswith("ms") for label in track["xAxisLabels"])
    finally:
        editor.set_note(None)
        parent.close()


def _luminance(css_color: str) -> float:
    red, green, blue = (int(part) for part in css_color[css_color.index("(") + 1 : -1].split(",")[:3])
    return (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255


def test_editor_controls_and_graph_are_dark_mode_aware(anki_mw) -> None:
    from aqt.theme import Theme

    previous_theme = anki_mw.pm.theme()
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_dark_mode_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    try:
        anki_mw.set_theme(Theme.DARK)
        editor, parent = open_editor(anki_mw, note)
        try:
            initial = wait_for_graph_state(editor, lambda state: state["graphButtonState"] == "graph")
            assert initial["graphButtonLabel"] == "Graph"

            track = click_graph_and_wait(
                editor, lambda state: state["sourceFilename"] == source.name and state["pitchPaths"] > 0
            )

            assert track["graphButtonLabel"] == "Redraw"
            assert track["graphButtonState"] == "redraw"
            colors = track["colors"]
            assert colors["cursor"] == "rgb(255, 138, 128)"  # the original's dark progress color
            assert _luminance(colors["pitch"]) > 0.6  # the theme's light text
            assert colors["intensity"] == colors["pitch"]
        finally:
            editor.set_note(None)
            parent.close()
    finally:
        anki_mw.set_theme(previous_theme)
        QApplication.processEvents()


def test_visualizer_uses_second_axis_for_long_clip(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_visualizer_long_source.wav"
    generate_tone(source, 14.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)

        assert track["durationMs"] >= 13_500
        assert any(label.endswith("s") for label in track["xAxisLabels"])
        assert not any(label.endswith("ms") for label in track["xAxisLabels"])
    finally:
        editor.set_note(None)
        parent.close()


def test_graph_redraw_resets_after_audio_edit_when_active(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_graph_redraw_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        generated_name = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        # The shown graph follows the edited file by itself (SPEC §5.5), as the original's resetGraphAfterEdit.
        track = wait_for_track(
            editor, lambda state: state["sourceFilename"] == generated_name and state["cursorMs"] == 0, timeout=10.0
        )

        assert track["graphButtonLabel"] == "Redraw"
        assert track["progressMs"] == 0
    finally:
        editor.set_note(None)
        parent.close()


def test_graph_hides_when_browser_editor_switches_to_another_note(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first_source = media_dir / "editor_switch_note_one.wav"
    second_source = media_dir / "editor_switch_note_two.wav"
    generate_tone(first_source, 1.0)
    generate_tone(second_source, 1.0)
    first_note = basic_audio_note(anki_mw, first_source.name)
    second_note = basic_audio_note(anki_mw, second_source.name)

    editor, parent = open_editor(anki_mw, first_note)
    try:
        first_track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == first_source.name)
        assert first_track["hidden"] is False

        editor.set_note(second_note, hide=False, focusTo=0)
        reset_state = wait_for_graph_state(
            editor,
            lambda state: (
                state["hidden"]
                and not state["active"]
                and not state["hasTrack"]
                and state["graphButtonLabel"] == "Graph"
            ),
        )
        assert reset_state["hidden"] is True

        second_track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == second_source.name)
        assert second_track["sourceFilename"] == second_source.name
    finally:
        editor.set_note(None)
        parent.close()
