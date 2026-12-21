"""A sound tag the user changes by hand (F-HIS-01, F-PLY-01): the toolbar follows the field's file.

Not one of the original's scenarios: the original's Play kept the file the toolbar was mounted with.
"""

from __future__ import annotations

import time
from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, status_js, type_into_field
from tests.e2e.helpers import _run_event_loop_step, generate_tone, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import (
    audio_probe_js,
    configure,
    install_audio_probe,
    stop_audio,
    trusted_click,
    wait_for_playback,
)

SOURCE_JS = "document.querySelector('.sae-controls[data-sae-ord=\"0\"]')?.dataset.saeSource ?? 'none'"


def _settle(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        _run_event_loop_step()


def test_hand_typed_sound_tag_plays_the_new_file_and_starts_a_new_history(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    old = media_dir / "editor_hand_edited_old.wav"
    new = media_dir / "editor_hand_edited_new.wav"
    generate_tone(old, 1.0)
    generate_tone(new, 1.0, "-af", "volume=0.5")
    note = basic_audio_note(anki_mw, old.name)
    configure(anki_mw, repeat_playback_by_default=False)

    editor, parent = open_editor(anki_mw, note)
    try:
        trusted_click(editor, button_selector("faster"))
        wait_for_js_condition(editor.web, SOURCE_JS, lambda value: value != old.name, timeout=10.0)
        wait_for_js_condition(editor.web, f"!document.querySelector({button_selector('undo')!r}).disabled", bool)
        stop_audio(editor)
        install_audio_probe(editor)

        type_into_field(editor, f"[sound:{new.name}]")
        wait_for_js_condition(editor.web, SOURCE_JS, lambda value: value == new.name, timeout=5.0)
        wait_for_condition(lambda: new.name in editor.note.fields[0], timeout=5.0, message="note not updated")
        wait_for_js_condition(editor.web, f"document.querySelector({button_selector('undo')!r}).disabled", bool)
        _settle(0.3)
        probe = wait_for_js_condition(editor.web, audio_probe_js(), lambda value: value is not None)
        assert probe["playCalls"] == 0  # following the file plays nothing
        assert probe["state"]["state"] == "stopped"

        trusted_click(editor, button_selector("play"))
        playing = wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert playing["src"] == new.name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_hand_removed_sound_tag_explains_play_and_edits(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_hand_removed_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False)
    error = "AQE-MEDIA-001: No [sound:...] reference found in the current field."

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_playback(editor, lambda state: state["label"] == "Play")
        type_into_field(editor, "No audio here", leave=True)
        wait_for_condition(
            lambda: editor.note.fields[0] == "No audio here", timeout=5.0, message=f"note: {editor.note.fields[0]!r}"
        )
        wait_for_js_condition(editor.web, SOURCE_JS, lambda value: value == "none", timeout=5.0)

        trusted_click(editor, button_selector("play"))
        wait_for_js_condition(editor.web, status_js(), lambda text: text == error, timeout=5.0)
        assert wait_for_playback(editor, lambda state: True)["state"] == "stopped"

        run_js(editor.web, "document.querySelector('.sae-status').textContent = ''")
        trusted_click(editor, button_selector("faster"))
        wait_for_js_condition(editor.web, status_js(), lambda text: text == error, timeout=5.0)
        wait_for_js_condition(editor.web, f"!document.querySelector({button_selector('faster')!r}).disabled", bool)
        assert editor.note.fields[0] == "No audio here"
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
