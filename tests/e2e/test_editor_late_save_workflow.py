"""Anki's page saves a field 600 ms after it changed, so an edit's save can come after the next edit is there.

Not in the original's e2e; CI's slow machines found it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition


@pytest.mark.parametrize("event", ["key", "blur"])
def test_a_late_save_of_the_last_edit_does_not_undo_the_next_one(anki_mw, monkeypatch, event: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"editor_late_save_{event}.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        first = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_js_condition(editor.web, f"!document.querySelector({button_selector('faster')!r}).disabled", bool)

        send, late, saved = editor.web.evalWithCallback, [], note.fields[0]

        def before_the_page_knows(js: str, done) -> None:
            if js.startswith("setFields(") and not late:
                shown = note.fields[0]
                editor.onBridgeCmd(f"{event}:0:{note.id}:{saved}")
                late.append((note.fields[0], shown))
            send(js, done)

        monkeypatch.setattr(editor.web, "evalWithCallback", before_the_page_knows)
        second = click_and_wait_for_new_file(editor, note, media_dir, "faster", first)
        ((kept, shown),) = late
        assert kept == shown and second in shown
        for name in (first, source.name):  # the history is whole
            wait_for_js_condition(editor.web, f"!document.querySelector({button_selector('undo')!r}).disabled", bool)
            click_selector(editor.web, button_selector("undo"), timeout=5.0)
            wait_for_condition(
                lambda name=name: sound_filename(note.fields[0]) == name,
                timeout=5.0,
                message=f"Undo did not give {name} back",
            )
    finally:
        editor.set_note(None)
        parent.close()
