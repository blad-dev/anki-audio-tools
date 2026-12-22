"""Repeat goes on through long runs of edits that wait for nothing but the new file (F-OPS-05..07).

Ported from the original's e2e/test_editor_real_media_transform_stress_workflow.py; its sine tones are a real recording
here. The recording is played by the page's own <audio>: conftest's guard sees to it that Anki's player gets nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.cursor_helpers import open_real_graph_editor, real_clip, real_mp3, shift_drag, wait_for_graph
from tests.e2e.editor_helpers import basic_audio_note, button_selector, click_and_wait_for_new_file, open_editor
from tests.e2e.helpers import wait_for_js_condition, wait_for_selector
from tests.e2e.playback_helpers import (
    audio_probe_js,
    configure,
    install_audio_probe,
    set_repeat,
    stop_audio,
    trusted_click,
)
from tests.e2e.test_editor_real_media_repeat_workflow import wait_for_real_playback

# name: (the clip, is its graph shown, is its middle selected, the edits)
SCENARIOS = {
    "hidden-speed-volume": (
        "ogg",
        False,
        False,
        "slower faster volume-up volume-down slower faster",
    ),
    "graph-speed-volume": ("mp3", True, False, "faster volume-up slower volume-down faster"),
    "selection-delete-rest": ("mp3", True, True, "delete-rest faster volume-up slower volume-down"),
    "selection-delete-selection": ("mp3", True, True, "delete-selection slower volume-down faster volume-up"),
    "heavy-processing": ("ogg", False, False, "convert remove-pauses reduce-size volume-up faster"),
    "seeded-shuffle": (
        "ogg",
        False,
        False,
        "convert slower volume-up remove-pauses faster reduce-size volume-down slower volume-up",
    ),
}


def _wait_for_repeat(editor, generated: str, predicate, timeout: float):
    return wait_for_js_condition(
        editor.web,
        audio_probe_js(),
        lambda value: (
            value is not None
            and value["state"]["src"] == generated
            and value["state"]["repeat"] is True
            and value["state"]["state"] == "playing"
            and value["paused"] is False
            and predicate(value)
        ),
        timeout=timeout,
    )


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_real_repeat_survives_mixed_generated_transform_stress(anki_mw, scenario: str) -> None:
    kind, graph, select, commands = SCENARIOS[scenario]
    clip = (real_mp3 if kind == "mp3" else real_clip)(anki_mw, name=f"stress_{scenario}.{kind}")
    settings = {"output_format": "mp3", "pause_aggressiveness": "normal", "size_reduction_mode": "normal"}
    if graph:
        editor, parent, _track = open_real_graph_editor(anki_mw, clip, **settings)
    else:
        configure(anki_mw, repeat_playback_by_default=False, **settings)
        editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, clip.name))
    try:
        wait_for_selector(editor.web, button_selector("play"), timeout=10.0)
        install_audio_probe(editor)
        set_repeat(editor, True)
        trusted_click(editor, button_selector("play"))
        wait_for_real_playback(editor)
        if select:
            shift_drag(editor, 0.25, 0.625)
            wait_for_graph(editor, lambda state: state["selection"] is not None)

        name = clip.name
        for command in commands.split():
            name = click_and_wait_for_new_file(editor, editor.note, Path(anki_mw.col.media.dir()), command, name)

        started = _wait_for_repeat(editor, name, lambda value: value["currentTimeMs"] >= 80, timeout=12.0)
        again = started["playCalls"] + 3
        timeout = max(10.0, started["durationMs"] / 1000 * 4 + 8)
        repeated = _wait_for_repeat(editor, name, lambda value: value["playCalls"] >= again, timeout=timeout)
        assert repeated["errorCode"] is None
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
