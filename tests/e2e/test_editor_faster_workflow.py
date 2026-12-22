"""M0 editor workflow: Faster renders through the engine, updates one field and saves; Play plays."""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    wait_for_single_controls,
)
from tests.e2e.helpers import (
    generate_tone,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js_condition,
)


def test_faster_replaces_the_field_with_a_faster_file_and_saves_the_note(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    generate_tone(media_dir / "faster_source.mp3", 3.0)
    note = basic_audio_note(anki_mw, "faster_source.mp3")
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, "faster_source.mp3")
        new_name = click_and_wait_for_new_file(editor, note, media_dir, "faster", "faster_source.mp3")
        assert new_name.startswith("faster_source__aqe_") and new_name.endswith(".mp3")
        assert note.fields[0] == f"Prompt [sound:{new_name}]"
        assert (media_dir / "faster_source.mp3").is_file(), "the original file is never touched"
        wait_for_condition(lambda: anki_mw.col.get_note(note.id).fields[0] == note.fields[0], timeout=5)
        wait_for_single_controls(editor, new_name)
        status = wait_for_js_condition(
            editor.web,
            "document.querySelector('.sae-controls .sae-status').textContent",
            lambda text: text == "Increased speed to x1.5.",
        )
        assert status
        assert wait_for_js_condition(
            editor.web,
            # Everything but Redo, which has nothing to redo yet, and the two that need a graph.
            "[...document.querySelectorAll('.sae-controls button')]"
            ".every((b) => b.disabled === /^(redo$|chorusing-)/.test(b.dataset.saeCommand))",
            lambda value: value is True,
        )
        second = click_and_wait_for_new_file(editor, note, media_dir, "faster", new_name)
        probe = anki_mw.col.media.dir()
        assert second != new_name and Path(probe, second).is_file()
    finally:
        editor.set_note(None)
        parent.close()


def test_play_plays_the_field_audio_in_the_page(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    generate_tone(media_dir / "play_source.wav", 2.0)
    note = basic_audio_note(anki_mw, "play_source.wav")
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, "play_source.wav")
        trusted_pointer_to_selector(editor.web, button_selector("play"), click=True)
        wait_for_js_condition(editor.web, "window.__snappyTest.playing(0)", lambda value: value is True, timeout=5)
        trusted_pointer_to_selector(editor.web, button_selector("play"), click=True)
        wait_for_js_condition(editor.web, "window.__snappyTest.playing(0)", lambda value: value is False, timeout=5)
    finally:
        editor.set_note(None)
        parent.close()
