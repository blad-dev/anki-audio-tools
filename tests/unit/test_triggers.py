"""Triggers: which rules run on a note, what they do to it, and what they remember (F-TRG)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from snappy_audio_editor.batch import Tools
from snappy_audio_editor.triggers import State, Triggers, jobs_for, read_rules

CONFIG = json.loads((Path(__file__).parents[2] / "addon/snappy_audio_editor/config.json").read_text(encoding="utf-8"))
GRAPH = CONFIG["audio_processing_presets"][0]["graph"]["parameters"]


def rule(name: str = "r", **changes: Any) -> dict[str, Any]:
    return {
        "id": name,
        "name": name,
        "enabled": True,
        "event": "edit",
        "note_type": {"id": 5, "name": "Basic"},
        "source_field": "Front",
        "action_type": "operation",
        "operation": "convert",
        "preset_id": None,
        "target_field": None,
        "parameters": {"target_format": "mp3"},
        **changes,
    }


def graph_rule(name: str = "g", **changes: Any) -> dict[str, Any]:
    return rule(name, operation="graph", target_field="Back", parameters={"graph_voice_range": "high"}, **changes)


class Note(dict[str, str]):
    id = 7

    def note_type(self) -> dict[str, Any]:
        return {"id": 5, "name": "Basic"}


class World:
    """A collection of one note, an engine that makes a file for every job, and Anki's threads, run when told."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.media, self.out = folder, folder / "media", folder / "out"
        self.media.mkdir()
        self.out.mkdir()
        self.saved = {"Front": self.clip("a.wav"), "Back": "old"}
        self.config = dict(CONFIG)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.during: Callable[[], None] = lambda: None  # happens while the engine works
        self.error = ""
        self.threads: list[Callable[[], None]] = []
        self.published: list[Any] = []
        self.restart()

    def restart(self) -> None:
        col = SimpleNamespace(path="/c.anki2", get_note=lambda _id: Note(self.saved), update_note=self.update)
        self.triggers = Triggers(col, self.folder, self.threads.append)
        self.triggers.on_changes = self.published.append

    def clip(self, name: str) -> str:
        (self.media / name).write_bytes(b"clip")
        return f"[sound:{name}]"

    def update(self, note: Note) -> str:
        self.saved = dict(note)
        return "changes"

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        self.during()
        if self.error:
            return {"error": {"code": "AQE-AUDIO-001", "message": self.error}}
        wanted = "svg" if method == "svg" else params["format"]
        extension = Path(params["source"]).suffix[1:] if wanted == "source" else wanted
        output = Path(params["output_dir"]) / f"{params['output_stem']}.{extension}"
        output.write_bytes(b"made")
        return {"ok": {"output": str(output)}}

    def add_media(self, path: Path) -> str:
        (self.media / path.name).write_bytes(path.read_bytes())
        return path.name

    def save(self, event: str = "edit") -> int:
        """The note was saved: how many jobs that makes."""
        tools = Tools(self.config, self.media, self.out, lambda n: self.folder / n, self.call, self.add_media)
        jobs = jobs_for(event, Note(self.saved), self.config, lambda: tools)
        self.triggers.add(jobs)
        return len(jobs)

    def work(self) -> None:
        while self.threads:
            self.threads.pop(0)()

    @property
    def state(self) -> dict[str, Any]:
        entries: dict[str, Any] = json.loads(State(self.folder, "/c.anki2").path.read_text(encoding="utf-8"))
        return entries


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.mark.parametrize(
    "broken",
    [
        {"event": "open"},
        {"id": " "},
        {"source_field": None},
        {"operation": "preset"},
        {"operation": "graph"},  # without a target
        {"target_field": "Back"},  # with one it has no use for
        {"action_type": "preset", "preset_id": "gone"},
        {"note_type": None},
    ],
)
def test_a_broken_rule_is_left_out_and_the_others_work(broken: dict[str, Any]) -> None:
    config = {**CONFIG, "audio_trigger_rules": [rule("a", **broken), "no rule", rule("b"), rule("b")]}
    assert [r.id for r in read_rules(config)] == ["b"]


@pytest.mark.parametrize(
    ("changes", "jobs"),
    [
        ({}, 1),
        ({"enabled": False}, 0),
        ({"event": "add"}, 0),
        ({"note_type": {"id": 6, "name": "Basic"}}, 0),
        ({"note_type": {"id": None, "name": "Basic"}}, 1),
        ({"source_field": "Back"}, 0),
        ({"source_field": "Gone"}, 0),
    ],
)
def test_which_rules_apply(world: World, changes: dict[str, Any], jobs: int) -> None:
    world.config["audio_trigger_rules"] = [rule(**changes)]
    assert world.save() == jobs


def test_a_file_is_worked_on_once_also_after_a_restart(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.save()
    world.work()
    made = world.saved["Front"]
    assert made.endswith(".mp3]") and made != "[sound:a.wav]"
    assert world.published == ["changes"]
    entry = world.state['[7,"r","Front"]']
    assert (entry["status"], f"[sound:{entry['last_handled_field_filename']}]") == ("succeeded", made)
    for _ in range(2):
        world.save()
        world.work()
        world.restart()
    assert len(world.calls) == 1 and world.saved["Front"] == made
    world.saved["Front"] = world.clip("b.wav")
    world.save()
    world.work()
    assert len(world.calls) == 2 and world.saved["Front"].startswith("[sound:b")


def test_a_changed_rule_works_on_the_same_file_again(world: World) -> None:
    faster = rule(operation="faster", parameters={"speed_step": 1.5})
    world.config["audio_trigger_rules"] = [faster]
    world.save()
    world.work()
    world.config["audio_trigger_rules"] = [{**faster, "name": "new name"}]
    world.save()
    world.work()
    assert len(world.calls) == 1
    world.config["audio_trigger_rules"] = [{**faster, "parameters": {"speed_step": 2.0}}]
    world.save()
    world.work()
    assert len(world.calls) == 2


def test_a_graph_takes_the_fields_place_with_the_rules_own_settings(world: World) -> None:
    world.config["audio_trigger_rules"] = [graph_rule()]
    world.save()
    world.work()
    method, params = world.calls[0]
    assert (method, params["settings"]["voice_range"], params["settings"]["smoothness"]) == (
        "svg",
        "high",
        "very_smooth",
    )
    assert world.saved["Back"].startswith('<img src="') and "old" not in world.saved["Back"]
    assert world.saved["Front"] == "[sound:a.wav]"
    world.save()
    world.work()
    assert len(world.calls) == 1


def test_a_preset_replaces_the_audio_and_the_target(world: World) -> None:
    steps = [{"id": "s", "operation": "faster", "parameters": {"speed_step": 1.5}}]
    preset = {"id": "p", "name": "P", "steps": steps, "graph": {"enabled": True, "parameters": GRAPH}}
    world.config["audio_processing_presets"] = [preset]
    changes = {"action_type": "preset", "operation": None, "preset_id": "p", "target_field": "Back"}
    world.config["audio_trigger_rules"] = [rule(**changes)]
    world.save()
    world.work()
    assert [method for method, _ in world.calls] == ["render", "svg"]
    assert world.saved["Front"] != "[sound:a.wav]"
    assert world.saved["Back"].startswith("<img") and world.saved["Back"].count("<img") == 1


def test_rules_on_the_same_field_follow_one_another(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule(), graph_rule()]
    assert world.save() == 2
    world.work()
    assert [method for method, _ in world.calls] == ["render", "svg"]
    assert f"[sound:{Path(world.calls[1][1]['path']).name}]" == world.saved["Front"]
    assert world.saved["Back"].startswith("<img")


def test_newer_audio_makes_the_older_job_obsolete(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.save()

    def edited_meanwhile() -> None:
        world.during = lambda: None
        world.saved["Front"] = world.clip("b.wav")
        world.save()

    world.during = edited_meanwhile
    world.work()
    assert [Path(params["source"]).name for _, params in world.calls] == ["a.wav", "b.wav"]
    assert world.saved["Front"].startswith("[sound:b") and world.published == ["changes"]


def test_a_field_changed_meanwhile_is_kept_and_the_next_save_tries_again(world: World) -> None:
    world.config["audio_trigger_rules"] = [graph_rule()]
    world.save()
    world.during = lambda: world.saved.update(Back="typed")
    world.work()
    assert world.saved["Back"] == "typed" and world.published == []
    assert world.state['[7,"g","Front"]']["status"] == "failed"
    world.during = lambda: None
    world.save()
    world.work()
    assert world.saved["Back"].startswith("<img")


@pytest.mark.parametrize("now", ["another file", "no audio"])
def test_a_graph_of_audio_that_is_gone_is_not_written(world: World, now: str) -> None:
    world.config["audio_trigger_rules"] = [graph_rule(event="add")]
    world.save("add")
    world.during = lambda: world.saved.update(Front=world.clip("b.wav") if now == "another file" else "")
    world.work()
    assert world.saved["Back"] == "old" and world.published == []
    assert not State(world.folder, "/c.anki2").entries


def test_a_failure_is_remembered_with_its_reason(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.error = "Invalid data."
    world.save()
    world.work()
    entry = world.state['[7,"r","Front"]']
    assert entry["status"] == "failed" and "Invalid data." in entry["last_error"]
    assert world.saved["Front"] == "[sound:a.wav]"


def test_audio_already_in_the_format_is_handled(world: World) -> None:
    world.saved["Front"] = world.clip("a.mp3")
    world.config["audio_trigger_rules"] = [rule()]
    world.save()
    world.work()
    assert world.calls == [] and world.state['[7,"r","Front"]']["status"] == "succeeded"


def test_closing_the_collection_drops_the_work(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.save()
    world.during = world.triggers.stop
    world.work()
    assert world.saved["Front"] == "[sound:a.wav]" and world.published == []
