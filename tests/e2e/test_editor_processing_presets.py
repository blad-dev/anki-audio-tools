"""Presets in the editor (F-PRE-02, F-TB-04, F-TB-10).

Ported from the original's e2e/test_processing_presets.py; the tests after the first are this version's own.
"""

from __future__ import annotations

import copy
import gc
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure
from tests.e2e.race_helpers import HeldReplies, generated_files

GRAPH = {
    "graph_voice_range": "bass",
    "graph_recording_condition": "auto",
    "graph_smoothness": "raw",
    "graph_connect_short_dropouts_ms": 80,
    "graph_voice_lock": "balanced",
}


def preset(name: str, *steps: tuple[str, dict[str, Any]], graph: bool = False) -> dict[str, Any]:
    return {
        "id": name.lower().replace(" ", "_"),
        "name": name,
        "steps": [{"id": f"s{i}", "operation": op, "parameters": p} for i, (op, p) in enumerate(steps)],
        "graph": {"enabled": graph, "parameters": copy.deepcopy(GRAPH)},
    }


@pytest.fixture
def requests(monkeypatch) -> list[tuple[str, dict[str, Any]]]:
    """What the add-on asks the engine for."""
    client = import_runtime_addon_module(".runtime").client()
    seen: list[tuple[str, dict[str, Any]]] = []
    request = client.request

    def note(method: str, params: dict[str, Any], **more: Any) -> int:
        if more.get("lane") != "background":
            seen.append((method, params))
        return request(method, params, **more)

    monkeypatch.setattr(client, "request", note)
    return seen


def left_over() -> list[Path]:
    return list(import_runtime_addon_module(".runtime").output_dir().iterdir())


def test_editor_runs_processing_preset_against_current_field(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_processing_preset_source.wav"
    generate_tone(source, 1.2)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, audio_processing_presets=[preset("Faster preset", ("faster", {"speed_step": 1.25}))])
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        click_selector(editor.web, button_selector("preset"), timeout=5.0)
        generated = wait_for_generated_file(note, media_dir, source.name)
        assert generated.startswith("editor_processing_preset_source__aqe_") and generated.count("__aqe_") == 1
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Faster preset", timeout=5.0)
        probe = import_runtime_addon_module(".runtime").client()
        lengths: list[int] = []
        probe.request(
            "probe",
            {"path": str(media_dir / generated)},
            callback=lambda reply: lengths.append(reply["ok"]["duration_ms"]),
        )
        wait_for_condition(lambda: bool(lengths), timeout=5.0, message="no probe")
        assert abs(lengths[0] - 960) <= 30
    finally:
        editor.set_note(None)
        parent.close()


def test_the_shipped_preset_runs_its_steps_on_each_others_files(anki_mw, requests) -> None:
    name = "Denoise, shorten pauses, louder"
    source = real_clip(anki_mw)
    before = generated_files(source.parent)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        click_selector(editor.web, button_selector("preset"), timeout=5.0)
        wait_for_js_condition(editor.web, status_js(), lambda text: text == f"Running {name}...")
        generated = wait_for_generated_file(note, source.parent, source.name)
        wait_for_js_condition(editor.web, status_js(), lambda text: text == name)
        jobs = [params for method, params in requests if method == "render"]
        assert [step["op"] for job in jobs for step in job["steps"]] == ["denoise", "shorten_pauses", "volume", "speed"]
        assert jobs[0]["source"] == str(source)
        for one, following in pairwise(jobs):
            assert Path(following["source"]).stem == one["output_stem"]
        assert Path(generated).stem.lower() == jobs[-1]["output_stem"].lower() and left_over() == []
        assert sorted([*before, generated]) == generated_files(source.parent)
        # One undo step takes all of it back.
        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(lambda: sound_filename(note.fields[0]) == source.name, timeout=5.0, message="not undone")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_preset_can_end_with_a_graph_or_be_one(anki_mw, requests) -> None:
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    both, graph = preset("Slow graph", ("slower", {"speed_step": 1.25}), graph=True), preset("Only graph", graph=True)
    configure(anki_mw, audio_processing_presets=[graph, both, preset("Same", ("convert", {"target_format": "source"}))])
    editor, parent = open_editor(anki_mw, note)

    def run(index: int) -> None:
        click_selector(editor.web, ".sae-controls[data-sae-ord='0'] [data-sae-menu='preset']", timeout=5.0)
        select = "document.querySelector('[data-testid=sae-split-0-preset-select]')"
        wait_for_js_condition(editor.web, f"!!{select}", lambda value: value is True)
        run_js(editor.web, f"{select}.value = '{index}'; {select}.dispatchEvent(new Event('change'))")
        click_selector(editor.web, "[data-sae-run='preset']", timeout=5.0)

    def last_settings() -> dict[str, Any]:
        return [params["settings"] for method, params in requests if method == "analyze"][-1]

    try:
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        run(0)
        track = wait_for_track(editor, lambda state: state["sourceFilename"] == source.name)
        assert track["status"] == "" and sound_filename(note.fields[0]) == source.name
        assert last_settings()["voice_range"] == "bass" and last_settings()["connect_short_dropouts_ms"] == 80
        run(1)
        generated = wait_for_generated_file(note, source.parent, source.name)
        wait_for_track(editor, lambda state: state["sourceFilename"] == generated)
        assert last_settings()["smoothness"] == "raw"
        run(2)
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Preset made no changes.")
        assert sound_filename(note.fields[0]) == generated
    finally:
        editor.set_note(None)
        parent.close()


def test_leaving_the_note_drops_the_rest_of_a_preset(anki_mw, monkeypatch) -> None:
    source = real_clip(anki_mw)
    before = generated_files(source.parent)
    note = basic_audio_note(anki_mw, source.name)
    steps = [("faster", {"speed_step": 1.1})] * 3
    configure(anki_mw, audio_processing_presets=[preset("Three", *steps)])
    editor, parent = open_editor(anki_mw, note)
    held = HeldReplies(monkeypatch)
    try:
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        click_selector(editor.web, button_selector("preset"), timeout=5.0)
        held.wait_arrived()
        editor.set_note(basic_audio_note(anki_mw, source.name), focusTo=0)
        held.allow_completion()
        held.wait_completed()
        wait_for_condition(lambda: left_over() == [], timeout=5.0, message="a file was left over")
        assert sound_filename(note.fields[0]) == source.name and generated_files(source.parent) == before
    finally:
        held.allow_completion()
        editor.set_note(None)
        parent.close()


def test_leaving_the_note_between_two_steps_drops_the_file_of_the_first(anki_mw, monkeypatch) -> None:
    """The engine has answered, and the note goes before the next step is asked for."""
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, audio_processing_presets=[preset("Three", *[("faster", {"speed_step": 1.1})] * 3)])
    client = import_runtime_addon_module(".runtime").client()
    deliver, waiting = client._deliver, []

    def held(callback, reply) -> None:
        if "next" in reply:
            waiting.append((callback, reply))
        else:
            deliver(callback, reply)

    monkeypatch.setattr(client, "_deliver", held)
    editor, parent = open_editor(anki_mw, note)
    gc.disable()  # it would delete the file too, some time
    try:
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        click_selector(editor.web, button_selector("preset"), timeout=5.0)
        wait_for_condition(lambda: bool(waiting), timeout=10.0, message="the first step did not end")
        assert len(left_over()) == 1
        editor.set_note(basic_audio_note(anki_mw, source.name), focusTo=0)
        deliver(*waiting.pop())
        wait_for_condition(lambda: left_over() == [], timeout=5.0, message="a file was left over")
    finally:
        gc.enable()
        editor.set_note(None)
        parent.close()


def test_no_preset_no_button_and_a_deleted_one_says_so(anki_mw) -> None:
    source = real_clip(anki_mw)
    configure(anki_mw, audio_processing_presets=[])
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_selector(editor.web, button_selector("play"), timeout=10.0)
        exists = f"!!document.querySelector({json.dumps(button_selector('preset'))})"
        wait_for_js_condition(editor.web, exists, lambda value: value is False)
        configure(anki_mw, audio_processing_presets=[preset("Gone", ("faster", {}))])
        editor.set_note(basic_audio_note(anki_mw, source.name), focusTo=0)
        wait_for_selector(editor.web, button_selector("preset"), timeout=10.0)
        configure(anki_mw, audio_processing_presets=[])  # another window saved the settings meanwhile
        click_selector(editor.web, button_selector("preset"), timeout=5.0)
        wait_for_js_condition(
            editor.web, status_js(), lambda text: text == "AQE-AUDIO-001: Unknown processing preset: gone"
        )
        wait_for_selector(editor.web, f"{button_selector('play')}:enabled", timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()
