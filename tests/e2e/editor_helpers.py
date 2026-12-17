"""Editor setup helpers for E2E tests (ported from the original's editor_note_helpers.py)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PyQt6.QtWidgets import QWidget

from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition


def basic_audio_note(anki_mw, audio_filename: str):
    notetype = anki_mw.col.models.by_name("Basic")
    assert notetype is not None
    note = anki_mw.col.new_note(notetype)
    note["Front"] = f"Prompt [sound:{audio_filename}]"
    note["Back"] = "Back"
    anki_mw.col.add_note(note, anki_mw.col.decks.id("Default"))
    return note


def sound_filename(field_html: str) -> str:
    match = re.search(r"\[sound:([^\]]+)\]", field_html)
    assert match is not None
    return match.group(1)


def button_selector(command: str, ord_: int = 0) -> str:
    return f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-command="{command}"]'


class EditorTestParent(QWidget):
    editor: Any | None = None

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.editor is not None:
            self.editor.cleanup()
            self.editor = None
        super().closeEvent(event)


def open_editor(anki_mw, note):
    from aqt.editor import Editor, EditorMode

    parent = EditorTestParent()
    container = QWidget(parent)
    parent.resize(1400, 900)
    parent.show()
    editor = Editor(anki_mw, container, parent, editor_mode=EditorMode.BROWSER)
    parent.editor = editor
    editor.set_note(note, hide=False, focusTo=0)
    return editor, parent


def wait_for_single_controls(editor, source_filename: str, timeout: float = 10.0) -> None:
    wait_for_js_condition(
        editor.web,
        "Array.from(document.querySelectorAll('.sae-controls')).map((node) => node.dataset.saeSource)",
        lambda value: value == [source_filename],
        timeout=timeout,
    )


def wait_for_generated_file(note, media_dir: Path, previous_name: str, field_index: int = 0) -> str:
    wait_for_condition(
        lambda: (
            (filename := sound_filename(note.fields[field_index])) != previous_name
            and "__aqe_" in filename
            and (media_dir / filename).is_file()
        ),
        timeout=30.0,
        message="Editor did not replace the field with a newly generated audio file",
    )
    return sound_filename(note.fields[field_index])


def click_and_wait_for_new_file(editor, note, media_dir: Path, command: str, previous_name: str) -> str:
    click_selector(editor.web, button_selector(command), timeout=5.0)
    return wait_for_generated_file(note, media_dir, previous_name)
