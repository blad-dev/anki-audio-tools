"""Edits, undo and redo while the fields' graphs draw themselves (F-GRA-09).

Ported from the original's e2e/test_editor_processing_graph_default_workflow.py.
"""

from __future__ import annotations

import shutil

import pytest

from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import (
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    status_js,
    three_audio_field_note,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure


@pytest.mark.parametrize(
    ("command", "summary"),
    [
        ("faster", "Increased speed to x1.5."),
        ("volume-up", "Increased volume by 15 dB."),
        ("remove-pauses", "Shortened pauses with Normal level."),
        ("pitch-hum", "Rendered pitch hum with Pitch-to-hum mode."),
    ],
)
def test_multi_field_processing_undo_redo_survives_graph_default_auto_analysis(
    anki_mw, command: str, summary: str
) -> None:
    source = real_mp3(anki_mw)
    names = [f"graph_default_{command}_{index}.mp3" for index in range(3)]
    for name in names:
        shutil.copyfile(source, source.with_name(name))
    note = three_audio_field_note(anki_mw, (names[0], names[1], names[2]))
    configure(anki_mw, show_graph_by_default=True)
    editor, parent = open_editor(anki_mw, note)

    def settled(text: str, filename: str) -> None:
        wait_for_js_condition(editor.web, status_js(), lambda status: status == text, timeout=10.0)
        for ord_, name in enumerate((filename, names[1], names[2])):
            wait_for_track(editor, lambda state, name=name: state["sourceFilename"] == name, ord_)
        # The graphs arriving do not wipe what the operation said.
        wait_for_js_condition(editor.web, status_js(), lambda status: status == text, timeout=1.0)

    def step(button: str, filename: str) -> None:
        click_selector(editor.web, button_selector(button), timeout=5.0)
        wait_for_condition(lambda: sound_filename(note.fields[0]) == filename, timeout=5.0, message=button)

    try:
        # At once: the graphs may still be on their way.
        generated = click_and_wait_for_new_file(editor, note, source.parent, command, names[0])
        settled(summary, generated)
        step("undo", names[0])
        settled("Undid: Original audio.", names[0])
        step("redo", generated)
        settled(f"Redid: {summary}", generated)
        assert [sound_filename(note.fields[ord_]) for ord_ in (1, 2)] == names[1:]
    finally:
        editor.set_note(None)
        parent.close()
