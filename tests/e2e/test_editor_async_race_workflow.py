"""Results that come back after the editor moved on are dropped (F-OPS-22, SPEC §5.2 rule 4).

Ported from the original's e2e/test_editor_async_race_workflow.py. The region scenario waits for M2.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, sound_filename
from tests.e2e.helpers import click_selector, generate_tone, wait_for_js_condition, wait_for_selector
from tests.e2e.race_helpers import HeldReplies, generated_files


def test_stale_standard_render_does_not_mutate_new_note_or_write_media(anki_mw, monkeypatch) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    before_generated = generated_files(media_dir)
    first_audio = media_dir / "sae_race_first.wav"
    second_audio = media_dir / "sae_race_second.wav"
    generate_tone(first_audio, 0.35)
    generate_tone(second_audio, 0.35)
    note_a = basic_audio_note(anki_mw, first_audio.name)
    note_b = basic_audio_note(anki_mw, second_audio.name)
    editor, parent = open_editor(anki_mw, note_a)

    media = anki_mw.col.media
    added: list[str] = []
    add_file = media.add_file
    monkeypatch.setattr(media, "add_file", lambda path: added.append(path) or add_file(path))
    held = HeldReplies(monkeypatch)
    try:
        wait_for_selector(editor.web, button_selector("faster"))
        click_selector(editor.web, button_selector("faster"))
        held.wait_arrived()  # the render is done; its media copy waits
        editor.set_note(note_b, hide=False, focusTo=0)
        wait_for_js_condition(
            editor.web,
            "document.querySelector('.sae-controls[data-sae-ord=\"0\"]')?.dataset.saeSource",
            lambda value: value == second_audio.name,
            timeout=10.0,
        )
        held.allow_completion()
        held.wait_completed()
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({json.dumps(button_selector('faster'))})?.disabled === false",
            lambda value: value is True,
            timeout=5.0,
        )

        assert sound_filename(note_a.fields[0]) == first_audio.name
        assert sound_filename(editor.note.fields[0]) == second_audio.name
        assert sound_filename(note_b.fields[0]) == second_audio.name
        assert added == []
        assert generated_files(media_dir) == before_generated
    finally:
        held.allow_completion()
        editor.set_note(None)
        parent.close()
