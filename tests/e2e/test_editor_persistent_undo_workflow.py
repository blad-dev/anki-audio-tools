"""Persistent undo across editor sessions (F-HIS-02).

Ported from the original's e2e/test_editor_persistent_undo_workflow.py.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.persistent_undo_helpers import reset_persistent_undo_db


def wait_for_history_button(editor, command: str, *, disabled: bool) -> None:
    wait_for_js_condition(
        editor.web,
        f"(() => {{ const b = document.querySelector({button_selector(command)!r}); "
        "return b ? { disabled: b.disabled === true } : null; })()",
        lambda state: state is not None and state["disabled"] is disabled,
        timeout=10.0,
    )


def test_persistent_undo_restores_last_edit_after_reopening_editor(anki_mw) -> None:
    reset_persistent_undo_db(anki_mw)
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_persistent_undo_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
    finally:
        editor.set_note(None)
        parent.close()

    reopened, reopened_parent = open_editor(anki_mw, note)
    try:
        wait_for_history_button(reopened, "undo", disabled=False)
        click_selector(reopened.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == source.name,
            timeout=5.0,
            message="Persistent undo did not restore the original audio reference",
        )
        assert generated != source.name
        assert (media_dir / generated).is_file()
    finally:
        reopened.set_note(None)
        reopened_parent.close()


def test_persistent_undo_is_unavailable_after_original_media_is_removed(anki_mw) -> None:
    reset_persistent_undo_db(anki_mw)
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_persistent_undo_missing_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
    finally:
        editor.set_note(None)
        parent.close()

    def removed() -> bool:
        # Windows refuses while Anki's media server still sends the clip to the closed page.
        try:
            source.unlink()
        except PermissionError:
            return False
        return True

    wait_for_condition(removed, message="the original to be free")
    reopened, reopened_parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(reopened, generated)
        wait_for_history_button(reopened, "undo", disabled=True)
        assert sound_filename(note.fields[0]) == generated
    finally:
        reopened.set_note(None)
        reopened_parent.close()
