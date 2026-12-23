"""Graph edge cases: Redraw, cursor mapping at several widths, silence, and a failed analysis (F-GRA-01).

Ported from the original's e2e/test_editor_graph_visualizer_edges_workflow.py. The original made the analysis
fail by patching its Python analyzer; v2 analyzes in the engine, so the port hands the engine a file it cannot
read instead.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QApplication

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
)
from tests.e2e.graph_helpers import click_graph_and_wait, lavfi_audio, wait_for_graph_state
from tests.e2e.helpers import click_selector, generate_tone, run_js, wait_for_js_condition


def test_redraw_button_resets_cursor_and_reanalyzes_current_clip(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_redraw_reset_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        first = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        run_js(editor.web, "window.__snappyTest.setCursor(0, 1500)")
        wait_for_graph_state(editor, lambda state: state["cursorMs"] == 1500)

        redrawn = click_graph_and_wait(
            editor,
            lambda state: (
                state["sourceFilename"] == source.name
                and state["cursorMs"] == 0
                and state["analyses"] > first["analyses"]
            ),
        )

        assert redrawn["graphButtonLabel"] == "Redraw"
    finally:
        editor.set_note(None)
        parent.close()


def test_cursor_normalization_matches_pointer_position_at_multiple_widths(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_cursor_widths_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        errors = []
        redrawn_at = wait_for_graph_state(editor, lambda state: True)["plot"]["redrawnAt"]
        # The web view fills the editor's own widget (640 px wide at first), not the parent window.
        for width in (1000, 640, 1400):
            editor.widget.resize(width, 800)
            QApplication.processEvents()
            plot = wait_for_graph_state(
                editor, lambda state, after=redrawn_at: state["plot"]["redrawnAt"] > after, timeout=5.0
            )["plot"]
            redrawn_at = plot["redrawnAt"]
            for ratio in (0.25, 0.5, 0.75):
                target = plot["left"] + plot["width"] * ratio
                result = wait_for_js_condition(
                    editor.web,
                    f"window.__snappyTest.setCursorAtClientX(0, {target})",
                    lambda value: value is not None,
                    timeout=5.0,
                )
                errors.append(abs(result["cursorX"] - target))
                assert abs(result["cursorMs"] - 2000 * ratio) < 2000 / plot["width"] * 2
        assert max(errors) < 4
    finally:
        editor.set_note(None)
        parent.close()


def test_visualizer_splits_internal_silence_into_separate_pitch_paths(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_internal_silence_source.wav"
    lavfi_audio(
        source,
        "sine=frequency=220:duration=0.4[a];anullsrc=r=44100:cl=mono,atrim=duration=0.45[b];"
        "sine=frequency=330:duration=0.4[c];[a][b][c]concat=n=3:v=0:a=1",
    )
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)

        assert track["pitchPaths"] >= 2
        assert track["intensityPoints"] > 0
    finally:
        editor.set_note(None)
        parent.close()


def test_silence_visualizer_renders_pitch_gaps_without_crashing(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_silence_source.wav"
    lavfi_audio(source, "anullsrc=r=16000:cl=mono,atrim=duration=0.7")
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)

        assert track["intensityPoints"] > 0
        assert track["pitchPaths"] == 0
        assert track["flag"] == "0 ms / -- Hz"
    finally:
        editor.set_note(None)
        parent.close()


def test_visualizer_failure_is_non_mutating_and_edit_buttons_still_work(anki_mw, monkeypatch, tmp_path) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_visualizer_failure_source.wav"
    generate_tone(source, 1.2)
    note = basic_audio_note(anki_mw, source.name)
    unreadable = tmp_path / "unreadable.wav"
    unreadable.write_bytes(b"RIFF\x00\x00\x00\x00WAVEnot audio at all")
    monkeypatch.setattr(import_runtime_addon_module(".editor_graph"), "analysis_source", lambda _fs: unreadable)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("graph"), timeout=5.0)
        failed = wait_for_graph_state(
            editor, lambda state: state["statusKind"] == "error" and not state["allButtonsDisabled"]
        )
        assert failed["status"].startswith("AQE-GRAPH-001: ")
        assert failed["hasTrack"] is False
        assert sound_filename(note.fields[0]) == source.name

        generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        assert generated != source.name
        assert (media_dir / generated).is_file()
    finally:
        editor.set_note(None)
        parent.close()
