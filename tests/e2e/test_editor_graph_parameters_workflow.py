"""The Graph menu's smoothness reaches the analysis, for files Praat reads and files FFmpeg decodes (F-GRA-11).

Ported from the original's e2e/test_editor_graph_parameters_workflow.py. The original's second case forced its
ffmpeg/PCM fallback analyzer; v2 has none (D7): Praat analyzes FFmpeg's samples for the formats it cannot read
itself (Ogg here), so that case checks the FFmpeg path instead.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait, lavfi_audio, wait_for_graph_state
from tests.e2e.helpers import click_selector
from tests.e2e.playback_helpers import configure


def _pick_smoothness(editor, value: str) -> None:
    click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="graph"]', timeout=5.0)
    click_selector(editor.web, f'[data-testid="sae-graph-smoothness-{value}"]', timeout=5.0)
    wait_for_graph_state(editor, lambda state: state["settings"]["smoothness"] == value)


def _smoothness_thins_the_pitch_line(anki_mw, name: str, frequency: int, decoder: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / name
    lavfi_audio(source, f"sine=frequency={frequency}:duration=1.0")
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, graph_smoothness="raw")

    editor, parent = open_editor(anki_mw, note)
    try:
        raw = click_graph_and_wait(
            editor,
            lambda state: (
                state["sourceFilename"] == source.name and state["decoder"] == decoder and state["pitchPaths"] > 0
            ),
        )
        assert raw["settings"]["smoothness"] == "raw"

        _pick_smoothness(editor, "very_smooth")
        smooth = click_graph_and_wait(
            editor,
            lambda state: state["analyses"] > raw["analyses"] and state["settings"]["smoothness"] == "very_smooth",
        )

        assert smooth["pitchPaths"] == raw["pitchPaths"]
        assert smooth["pitchPoints"] < raw["pitchPoints"] * 0.7
    finally:
        editor.set_note(None)
        parent.close()


def test_graph_smoothness_changes_real_praat_rendered_pitch_density(anki_mw) -> None:
    _smoothness_thins_the_pitch_line(anki_mw, "editor_graph_smoothness_praat.wav", 440, "praat")


def test_graph_smoothness_changes_real_ffmpeg_pcm_rendered_pitch_density(anki_mw) -> None:
    _smoothness_thins_the_pitch_line(anki_mw, "editor_graph_smoothness_ffmpeg.ogg", 220, "ffmpeg")
