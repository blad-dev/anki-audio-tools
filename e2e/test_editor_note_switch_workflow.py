"""E2E tests for selecting another note in an open editor."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtTest import QTest

from e2e.editor_note_helpers import (
    _basic_audio_note,
    _configure_ffmpeg,
    _open_editor,
)
from e2e.helpers import generate_tone, run_js, wait_for_js, wait_for_js_condition

_KEY_REPEAT_MS = 50
_RECORD_BUILT_CONTROLS = """
(() => {
  window.__builtControls = new Set();
  new MutationObserver(() => document.querySelectorAll(".aqe-controls").forEach((controls) => {
    window.__builtControls.add(controls.dataset.aqeSourceFilename);
  })).observe(document.body, { childList: true, subtree: true });
})()
"""


def test_next_note_reuses_the_loaded_editor_program(anki_mw, ffmpeg_config) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = ("editor_note_switch_first.wav", "editor_note_switch_second.wav")
    for source in sources:
        generate_tone(ffmpeg_config, media_dir / source, duration_s=0.4)
    first, second = (_basic_audio_note(anki_mw, source) for source in sources)
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=False)

    editor, parent = _open_editor(anki_mw, first)
    try:
        _wait_for_single_controls(editor, sources[0])
        run_js(editor.web, "window.__aqeEditorInitialize.loadedForFirstNote = true")

        editor.set_note(second, hide=False, focusTo=0)

        _wait_for_single_controls(editor, sources[1])
        wait_for_js_condition(
            editor.web,
            "window.__aqeEditorInitialize.loadedForFirstNote === true",
            lambda value: value is True,
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_skipped_notes_get_no_controls(anki_mw, ffmpeg_config) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = [f"editor_note_skip_{index}.wav" for index in range(8)]
    for source in sources:
        generate_tone(ffmpeg_config, media_dir / source, duration_s=0.4)
    notes = [_basic_audio_note(anki_mw, source) for source in sources]
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=False)

    editor, parent = _open_editor(anki_mw, notes[0])
    try:
        _wait_for_single_controls(editor, sources[0])
        run_js(editor.web, _RECORD_BUILT_CONTROLS)

        for note in notes[1:]:
            editor.set_note(note, hide=False, focusTo=0)
            QTest.qWait(_KEY_REPEAT_MS)

        _wait_for_single_controls(editor, sources[-1])
        built = wait_for_js(editor.web, "[...window.__builtControls]")
        # The first note follows after a break and gets controls; a stall of the computer may add one.
        assert len(built) <= 3, built
    finally:
        editor.set_note(None)
        parent.close()


def _wait_for_single_controls(editor, source_filename: str) -> None:
    wait_for_js_condition(
        editor.web,
        "Array.from(document.querySelectorAll('.aqe-controls')).map((node) => node.dataset.aqeSourceFilename)",
        lambda value: value == [source_filename],
        timeout=10.0,
    )
