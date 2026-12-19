"""Play after an edit (F-PLY-03).

Ported from the original's e2e/test_editor_post_edit_playback_workflow.py. The two graph scenarios wait
for M2. The original's Python waited for a "post-edit playback ready" event from the page before it started
playback; v2 starts playback in the page when the new file arrives, so the ready-event scenario delays that
arrival instead and checks that the new file still plays.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_generated_file
from tests.e2e.helpers import generate_tone, run_js, wait_for_js_condition, wait_for_selector
from tests.e2e.playback_helpers import audio_probe_js, stop_audio, trusted_click


def _wait_for_real_playback_of(editor, filename: str):
    return wait_for_js_condition(
        editor.web,
        audio_probe_js(),
        lambda value: (
            value is not None
            and value["state"]["src"] == filename
            and value["state"]["state"] == "playing"
            and value["paused"] is False
            and value["currentTimeMs"] > 50
        ),
        timeout=6.0,
    )


def test_standard_edit_plays_new_generated_audio(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_post_edit_playback_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster"), timeout=10.0)
        trusted_click(editor, button_selector("faster"))
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        playing = _wait_for_real_playback_of(editor, generated_name)

        assert playing["state"]["label"] == "Pause"
        assert playing["errorCode"] is None
        assert generated_name != source.name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_post_edit_playback_waits_for_frontend_ready_event(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_post_edit_playback_retry_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster"), timeout=10.0)
        run_js(
            editor.web,
            """
            (() => {
              const runtime = window.__snappy;
              const receive = runtime.receive.bind(runtime);
              runtime.receive = (event) => {
                if (event.type !== "field") return receive(event);
                runtime.receive = receive;
                setTimeout(() => receive(event), 1500);
              };
            })()
            """,
        )
        trusted_click(editor, button_selector("faster"))
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        playing = _wait_for_real_playback_of(editor, generated_name)

        assert playing["state"]["label"] == "Pause"
        assert playing["errorCode"] is None
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
