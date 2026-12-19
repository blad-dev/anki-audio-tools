"""Repeat survives edits: each new file keeps playing in a loop (F-PLY-02, F-PLY-03).

Ported from the original's e2e/test_editor_real_media_post_edit_repeat_workflow.py. The scenarios that
select a region on the graph wait for M2. "Hidden" meant no graph shown; v2 has none yet in M1.
"""

from __future__ import annotations

from tests.e2e.editor_helpers import button_selector, wait_for_generated_file
from tests.e2e.helpers import click_selector, wait_for_js_condition
from tests.e2e.playback_helpers import audio_probe_js, install_audio_probe, set_repeat, stop_audio, trusted_click
from tests.e2e.test_editor_real_media_repeat_workflow import (
    MEDIA_FIXTURE_DIR,
    open_real_media_editor,
    wait_for_real_playback,
)

SPEED_SEQUENCE = [
    ("slower", "Decreased speed to x1.5."),
    ("faster", "Increased speed to x1.5."),
    ("slower", "Decreased speed to x1.5."),
]


def _wait_for_generated_repeat_playback(editor, generated_name: str, minimum_play_calls: int):
    return wait_for_js_condition(
        editor.web,
        audio_probe_js(),
        lambda value: (
            value is not None
            and value["state"]["src"] == generated_name
            and value["state"]["repeat"] is True
            and value["state"]["state"] == "playing"
            and value["paused"] is False
            and value["currentTimeMs"] >= 120
            and value["playCalls"] >= minimum_play_calls
        ),
        timeout=12.0,
    )


def _run_speed_sequence(anki_mw, *, wait_for_each_status: bool) -> None:
    media_dir, source, note, editor, parent = open_real_media_editor(
        anki_mw, MEDIA_FIXTURE_DIR / "forvo_Vertrag.ogg", repeat_playback_by_default=False
    )
    try:
        install_audio_probe(editor)
        set_repeat(editor, True)
        trusted_click(editor, button_selector("play"))
        initial = wait_for_real_playback(editor)

        previous_name = source.name
        for command, expected_status in SPEED_SEQUENCE:
            click_selector(editor.web, button_selector(command), timeout=5.0)
            previous_name = wait_for_generated_file(note, media_dir, previous_name)
            if wait_for_each_status:
                wait_for_js_condition(
                    editor.web,
                    "document.querySelector('.sae-controls[data-sae-ord=\"0\"] .sae-status').textContent",
                    lambda text, expected=expected_status: text == expected,
                    timeout=10.0,
                )

        final = _wait_for_generated_repeat_playback(editor, previous_name, initial["playCalls"] + 3)
        assert final["errorCode"] is None
        assert final["loop"] is False
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_real_hidden_repeat_speed_sequence_uses_generated_html_audio(anki_mw) -> None:
    _run_speed_sequence(anki_mw, wait_for_each_status=True)


def test_real_hidden_repeat_rapid_speed_sequence_uses_last_generated_html_audio(anki_mw) -> None:
    _run_speed_sequence(anki_mw, wait_for_each_status=False)
