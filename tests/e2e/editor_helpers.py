"""Editor setup helpers for E2E tests (ported from the original's editor_note_helpers.py)."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from PyQt6.QtWidgets import QWidget

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.helpers import click_selector, trusted_pointer_to_selector, wait_for_condition, wait_for_js_condition


def basic_audio_note(anki_mw, *audio_filenames: str):
    notetype = anki_mw.col.models.by_name("Basic")
    assert notetype is not None
    note = anki_mw.col.new_note(notetype)
    note["Front"] = "Prompt " + " ".join(f"[sound:{name}]" for name in audio_filenames)
    note["Back"] = "Back"
    anki_mw.col.add_note(note, anki_mw.col.decks.id("Default"))
    return note


def three_audio_field_note(anki_mw, audio_filenames: tuple[str, str, str]):
    models = anki_mw.col.models
    notetype = models.by_name("SAE E2E Three Audio Fields")
    if notetype is None:
        notetype = models.new("SAE E2E Three Audio Fields")
        for name in ("One", "Two", "Three"):
            models.add_field(notetype, models.new_field(name))
        template = models.new_template("Card 1")
        template["qfmt"] = "{{One}}"
        template["afmt"] = "{{FrontSide}}<hr>{{Two}} {{Three}}"
        models.add_template(notetype, template)
        models.add(notetype)
        notetype = models.by_name("SAE E2E Three Audio Fields")
    note = anki_mw.col.new_note(notetype)
    for index, filename in enumerate(audio_filenames):
        note.fields[index] = f"Field {index + 1} [sound:{filename}]"
    anki_mw.col.add_note(note, anki_mw.col.decks.id("Default"))
    return note


def editor_token(editor) -> str:
    """The note token the page's commands carry, as Python issued it."""
    return import_runtime_addon_module(".editor").SESSIONS[editor].token


def status_js(ord_: int = 0) -> str:
    """The status text, without the Help link or Convert to MP3 that may follow it."""
    status = f"document.querySelector('.sae-controls[data-sae-ord=\"{ord_}\"] .sae-status')"
    return f"(n => n && (n.firstChild ? n.firstChild.textContent : ''))({status})"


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
        self.deleteLater()  # as Anki's windows go: a modal dialog tells every widget there is that it is blocked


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


def activate(editor) -> None:
    """Make the editor's window the active one, as a user's is: only then does its page get focus events.

    Under X11 a window manager does that, and xvfb has none; offscreen treats every shown window as active anyway.
    """
    from PyQt6.QtTest import QTest

    window = editor.web.window()
    window.activateWindow()
    if not QTest.qWaitForWindowActive(window, 5000):
        raise TimeoutError("editor window not active")
    editor.web.setFocus()
    wait_for_js_condition(editor.web, "document.hasFocus()", bool)


def press_shortcut(editor, key: str) -> None:
    """Press Ctrl+Shift with the letter or ``Space``, wherever the focus is; on a Mac with the letter it has there."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    if sys.platform == "darwin":
        key = {"Z": "J", "Y": "K", "K": "E", "W": "U"}.get(key, key)
    held = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    focused = QApplication.focusWidget()
    assert focused is not None, "no window has the focus: call activate(editor) first"  # Qt would end the whole run
    QTest.keyClick(focused, getattr(Qt.Key, f"Key_{key}"), held)


def type_into_field(editor, text: str, ord_: int = 0, *, leave: bool = False) -> None:
    """Replace the field's content by typing, as a user does: a real click into it, Ctrl+A, then the keys.

    Anki's own page then stores the field (its typing timer); ``leave`` presses Tab to leave the field too.
    """
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    activate(editor)
    field = f'.field-container[data-index="{ord_}"]'
    editable = f"document.querySelector('{field} .rich-text-editable')?.shadowRoot?.querySelector('anki-editable')"
    wait_for_js_condition(editor.web, f"!!{editable}", bool, timeout=10.0)
    # The field itself, not whatever else of the window has the focus: the keys go there. A toolbar that appears just
    # then moves the field from under the pointer; a user clicks again.
    focused = f"!!document.querySelector('{field}').contains(document.activeElement)"
    for last in (False, False, True):
        trusted_pointer_to_selector(editor.web, f"{field} .rich-text-input", click=True)
        try:
            wait_for_js_condition(editor.web, focused, bool)
            break
        except TimeoutError:
            if last:
                raise

    def in_page() -> bool:
        widget = QApplication.focusWidget()
        return widget is not None and (widget is editor.web or editor.web.isAncestorOf(widget))

    wait_for_condition(in_page, timeout=5.0, message="field not focused")
    widget = QApplication.focusWidget()
    QTest.keyClick(widget, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(widget, text)
    wait_for_js_condition(editor.web, f"{editable}.textContent", lambda shown: shown == text, timeout=5.0)
    if leave:
        QTest.keyClick(widget, Qt.Key.Key_Tab)
