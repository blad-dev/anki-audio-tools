"""Play and Pause with HTML audio (F-PLY-01, F-TB-06).

Ported from the original's e2e/test_editor_playback_workflow.py. The scenarios that place the cursor on
the graph wait for M2; play-from-zero opened the graph only as setup, so its port leaves that step out until
M2. The original faked the audio clock; these play the real file through the webview.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, sound_filename, status_js
from tests.e2e.helpers import generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click, wait_for_playback


def test_play_without_graph_shown_uses_html_pause_button_until_playback_ends(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_no_graph_html_playback_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_playback(editor, lambda state: state["label"] == "Play" and state["state"] == "stopped")
        trusted_click(editor, button_selector("play"))
        playing = wait_for_playback(editor, lambda state: state["state"] == "playing")
        wait_for_js_condition(
            editor.web,
            "window.__snappyTest.audio(0).currentTime",
            lambda value: value is not None and value > 0.1,
            timeout=5.0,
        )
        ended = wait_for_playback(editor, lambda state: state["state"] == "stopped", timeout=5.0)

        assert playing["label"] == "Pause"
        assert playing["src"] == source.name
        assert ended["label"] == "Play"
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_play_after_field_changes_to_missing_media_shows_error(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_missing_media_playback_source.wav"
    missing_name = "editor_missing_media_playback_missing.wav"
    missing_field = f"Prompt [sound:{missing_name}]"
    generate_tone(source, 1.0)
    (media_dir / missing_name).unlink(missing_ok=True)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_playback(editor, lambda state: state["label"] == "Play")
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        wait_for_playback(editor, lambda state: state["state"] == "stopped", timeout=5.0)

        note.fields[0] = missing_field
        editor.set_note(note, hide=False, focusTo=0)
        wait_for_js_condition(
            editor.web,
            "document.querySelector('.sae-controls[data-sae-ord=\"0\"]')?.dataset.saeSource",
            lambda value: value == missing_name,
            timeout=5.0,
        )
        wait_for_condition(lambda: editor.note.fields[0] == missing_field, timeout=5.0, message="note not updated")

        trusted_click(editor, button_selector("play"))
        text = wait_for_js_condition(
            editor.web,
            status_js(),
            lambda value: value is not None and value.startswith("AQE-MEDIA-002:"),
            timeout=5.0,
        )
        status = wait_for_js_condition(
            editor.web,
            "(() => { const node = document.querySelector('.sae-controls[data-sae-ord=\"0\"] .sae-status');"
            " return { kind: node.dataset.kind, title: node.title }; })()",
            lambda value: value is not None,
            timeout=5.0,
        )
        stopped = wait_for_playback(editor, lambda state: state["state"] == "stopped")

        assert text == "AQE-MEDIA-002: The referenced audio file was not found in Anki's media folder."
        assert status == {"kind": "error", "title": ""}
        assert stopped["label"] == "Play"
        assert note.fields[0] == missing_field
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_play_from_zero_uses_original_file_without_segment(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_play_zero_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False)
    before = sorted(path.name for path in media_dir.iterdir())

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_playback(editor, lambda state: state["state"] == "stopped")
        trusted_click(editor, button_selector("play"))
        playing = wait_for_js_condition(
            editor.web,
            "(() => { const a = window.__snappyTest.audio(0); const s = window.__snappyTest.playback(0);"
            " return a && s.state === 'playing' && !a.paused && a.currentTime > 0"
            " ? { src: s.src, ms: Math.round(a.currentTime * 1000), muted: a.muted, volume: a.volume } : null; })()",
            lambda value: value is not None,
            timeout=5.0,
        )

        assert playing["src"] == source.name
        assert playing["ms"] < 400
        assert playing["muted"] is False
        assert playing["volume"] == 1
        assert sorted(path.name for path in media_dir.iterdir()) == before
        assert sound_filename(note.fields[0]) == source.name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
