"""Repeat survives edits: each new file keeps playing in a loop (F-PLY-02, F-PLY-03).

Ported from the original's e2e/test_editor_real_media_post_edit_repeat_workflow.py. "Hidden" means no
graph shown. The scenarios that select a region on the graph are in test_editor_region_playback_workflow.py.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, status_js, wait_for_generated_file
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import click_selector, wait_for_js_condition, wait_for_selector
from tests.e2e.playback_helpers import (
    audio_probe_js,
    configure,
    install_audio_probe,
    set_repeat,
    stop_audio,
    trusted_click,
)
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


def _run_speed_sequence(anki_mw, *, wait_for_each_status: bool, graph: bool = False) -> None:
    media_dir, source, note, editor, parent = open_real_media_editor(
        anki_mw, MEDIA_FIXTURE_DIR / "forvo_Vertrag.ogg", repeat_playback_by_default=False
    )
    try:
        if graph:
            click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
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


def test_real_repeat_speed_sequence_without_intermediate_playback_waits(anki_mw) -> None:
    _run_speed_sequence(anki_mw, wait_for_each_status=True, graph=True)


def _generate_high_bitrate_mp3(path: Path, duration_s: float = 2.0) -> None:
    subprocess.run(
        [
            str(ffmpeg_tool("ffmpeg")),
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_s}",
            "-vn",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_real_repeat_speed_sequence_keeps_each_generated_audio_playing(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_real_repeat_speed_sequence_source.mp3"
    _generate_high_bitrate_mp3(source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("play"), timeout=10.0)
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        install_audio_probe(editor)
        set_repeat(editor, True)
        trusted_click(editor, button_selector("play"))
        initial = wait_for_real_playback(editor)

        previous_name = source.name
        minimum_play_calls = initial["playCalls"]
        for command, expected_status in SPEED_SEQUENCE:
            click_selector(editor.web, button_selector(command), timeout=5.0)
            generated_name = wait_for_generated_file(note, media_dir, previous_name)
            wait_for_js_condition(
                editor.web, status_js(), lambda text, expected=expected_status: text == expected, timeout=10.0
            )
            minimum_play_calls += 1
            playing = _wait_for_generated_repeat_playback(editor, generated_name, minimum_play_calls)
            assert playing["errorCode"] is None
            assert playing["loop"] is False
            previous_name = generated_name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
