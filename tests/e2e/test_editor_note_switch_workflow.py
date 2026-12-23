"""Selecting another note in an open editor (ported from linux-support:e2e/test_editor_note_switch_workflow.py).

F-FLD-04, P1. v2 builds controls at once instead of after a 120 ms debounce (ACCEPTANCE.md M0).
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtTest import QTest

from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_single_controls
from tests.e2e.helpers import click_selector, generate_tone, run_js, wait_for_js_condition

_KEY_REPEAT_MS = 50


def test_next_note_reuses_the_loaded_editor_program(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = ("editor_note_switch_first.wav", "editor_note_switch_second.wav")
    for source in sources:
        generate_tone(media_dir / source, 0.4)
    first, second = (basic_audio_note(anki_mw, source) for source in sources)

    editor, parent = open_editor(anki_mw, first)
    try:
        wait_for_single_controls(editor, sources[0])
        run_js(editor.web, "window.__snappy.loadedForFirstNote = true")

        editor.set_note(second, hide=False, focusTo=0)

        wait_for_single_controls(editor, sources[1])
        wait_for_js_condition(
            editor.web,
            "window.__snappy.loadedForFirstNote === true && document.querySelectorAll("
            "'script[src$=\"/editor-core.js\"]').length === 1",
            lambda value: value is True,
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_a_note_without_audio_right_after_the_first_one_gets_no_toolbar(anki_mw) -> None:
    """The program is still loading for the first note then; it showed that one's toolbar on the second."""
    source = "editor_note_switch_at_once.wav"
    generate_tone(Path(anki_mw.col.media.dir()) / source, 0.4)
    first, silent = basic_audio_note(anki_mw, source), basic_audio_note(anki_mw)
    editor, parent = open_editor(anki_mw, first)
    try:
        editor.set_note(silent, hide=False, focusTo=0)
        wait_for_js_condition(editor.web, "!!window.__snappy", bool)
        wait_for_js_condition(editor.web, "document.querySelectorAll('.sae-controls').length", lambda count: count == 0)
        editor.set_note(first, hide=False, focusTo=0)
        wait_for_single_controls(editor, source)
    finally:
        editor.set_note(None)
        parent.close()


def test_menus_load_on_first_use_once_per_page(anki_mw) -> None:
    """P12, SPEC §5.3: the popovers live in editor-lazy.js, fetched at the first menu and kept across notes."""
    media_dir = Path(anki_mw.col.media.dir())
    sources = ("editor_lazy_first.wav", "editor_lazy_second.wav")
    for source in sources:
        generate_tone(media_dir / source, 0.4)
    first, second = (basic_audio_note(anki_mw, source) for source in sources)
    lazy_scripts = "document.querySelectorAll('script[src$=\"/editor-lazy.js\"]').length"
    speed_toggle = '.sae-controls[data-sae-ord="0"] [data-sae-menu="speed"]'
    popover = '[data-testid="sae-split-0-speed-value"]'

    editor, parent = open_editor(anki_mw, first)
    try:
        wait_for_single_controls(editor, sources[0])
        wait_for_js_condition(editor.web, lazy_scripts, lambda value: value == 0)
        click_selector(editor.web, speed_toggle)
        wait_for_js_condition(editor.web, f"!!document.querySelector('{popover}')", lambda value: value is True)

        editor.set_note(second, hide=False, focusTo=0)
        wait_for_single_controls(editor, sources[1])
        click_selector(editor.web, speed_toggle)
        wait_for_js_condition(
            editor.web,
            f"!!document.querySelector('{popover}') && {lazy_scripts} === 1",
            lambda value: value is True,
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_skipped_notes_get_no_controls(anki_mw) -> None:
    """After rapid switching, exactly one set of controls exists, for the current note,
    and no stale engine work is applied."""
    media_dir = Path(anki_mw.col.media.dir())
    sources = ["editor_note_skip_long.mp3", *(f"editor_note_skip_{index}.wav" for index in range(1, 8))]
    generate_tone(media_dir / sources[0], 300.0)  # long enough that its edit is still running
    for source in sources[1:]:
        generate_tone(media_dir / source, 0.4)
    notes = [basic_audio_note(anki_mw, source) for source in sources]
    media_before = set(media_dir.iterdir())

    editor, parent = open_editor(anki_mw, notes[0])
    try:
        wait_for_single_controls(editor, sources[0])
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        for note in notes[1:]:
            editor.set_note(note, hide=False, focusTo=0)
            QTest.qWait(_KEY_REPEAT_MS)

        wait_for_single_controls(editor, sources[-1])
        QTest.qWait(500)
        wait_for_single_controls(editor, sources[-1])
        stored = anki_mw.col.get_note(notes[0].id)
        assert stored.fields[0] == f"Prompt [sound:{sources[0]}]"
        assert set(media_dir.iterdir()) == media_before, "a stale edit wrote media"
    finally:
        editor.set_note(None)
        parent.close()
