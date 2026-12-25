"""Triggers: which rules run on a note, what they do to it, and what they remember (F-TRG)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from snappy_audio_editor.batch import Tools
from snappy_audio_editor.triggers import (
    FOLDER,
    ChosenFormats,
    State,
    Triggers,
    audio_of,
    check_rules,
    jobs_for,
    read_rules,
    wanted_format,
)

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
        self.artifacts = folder / "user_files" / "aqe_artifacts"  # not there yet
        self.media.mkdir()
        self.out.mkdir()
        self.saved = {"Front": self.clip("a.wav"), "Back": "old"}
        self.config = dict(CONFIG)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.during: Callable[[], None] = lambda: None  # happens while the engine works
        self.error = ""
        self.threads: list[Callable[[], None]] = []
        self.published: list[Any] = []
        self.kept: list[tuple[str, str]] = []
        self.restart()

    def restart(self) -> None:
        col = SimpleNamespace(path="/c.anki2", get_note=self.note, update_note=self.update)
        self.triggers = Triggers(col, self.artifacts, self.threads.append)
        self.triggers.on_changes = self.published.append
        self.triggers.on_format_kept = lambda *file: self.kept.append(file)

    def note(self, note_id: int) -> Note:
        if note_id != Note.id:
            raise KeyError("no such note")
        return Note(self.saved)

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

    def save(self, event: str = "edit", by_toolbar: tuple[str, ...] = (), chosen: tuple[str, ...] = ()) -> int:
        """The note was saved: how many jobs that makes. ``by_toolbar``: the files our toolbar put into it.
        ``chosen``: those whose format the user chose, while the rules want MP3."""
        tools = Tools(self.config, self.media, self.out, lambda n: self.folder / n, self.call, self.add_media)
        jobs = jobs_for(
            event,
            Note(self.saved),
            self.config,
            lambda: tools,
            by_toolbar,
            lambda name, to: name in chosen and to == "mp3",
        )
        self.triggers.add(jobs)
        return len(jobs)

    def work(self) -> None:
        while self.threads:
            self.threads.pop(0)()

    @property
    def state(self) -> dict[str, Any]:
        entries: dict[str, Any] = json.loads(State(self.artifacts, "/c.anki2").path.read_text(encoding="utf-8"))
        return entries


@pytest.fixture
def world(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> Iterator[World]:
    caplog.set_level(logging.INFO)
    yield World(tmp_path)
    # What went wrong in a thread is only in the log.
    assert not [record for record in caplog.get_records("call") if record.levelno >= logging.ERROR]


@pytest.mark.parametrize(
    "broken",
    [
        {"event": "open"},
        {"id": " "},
        {"source_field": None},
        {"operation": "preset"},
        {"operation": "graph"},  # without a target
        {"target_field": "Back"},  # with one it has no use for
        {"operation": "graph", "target_field": "Front"},  # which would take the sound's place
        {"action_type": "preset", "preset_id": "gone"},
        {"note_type": None},
    ],
)
def test_a_broken_rule_is_left_out_and_the_others_work(
    broken: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    config = {**CONFIG, "audio_trigger_rules": [rule("a", **broken), "no rule", rule("b"), rule("b")]}
    assert [r.id for r in read_rules(config)] == ["b"]
    assert [line.partition(": ")[0] for line in caplog.messages] == ["a trigger rule is not used"] * 3
    assert caplog.messages[1:] == [
        "a trigger rule is not used: Trigger rule must be an object",
        "a trigger rule is not used: Duplicate trigger rule ID: b",
    ]


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        ("no rule", "Trigger rule must be an object"),
        (rule(name=""), "Trigger name must be a text"),
        (rule(id=None), "Trigger rule ID must be a text"),
        (rule(event="open"), "Invalid trigger event: open"),
        (rule(source_field=" "), "Trigger source field must be a text"),
        (rule(note_type=None), "Trigger note type and parameters must be objects"),
        (rule(note_type={"id": 5}), "Trigger note type name must be a text"),
        (rule(operation="hum"), "Unsupported trigger operation: hum"),
        (rule(action_type="share"), "Invalid trigger action type: share"),
        (rule(target_field="Back"), "A trigger rule needs a target field for its graph, and only for that"),
        (graph_rule() | {"target_field": "Front"}, "The graph of a trigger rule cannot replace its source field"),
    ],
)
def test_settings_say_what_is_wrong_with_a_rule(broken: Any, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        check_rules({**CONFIG, "audio_trigger_rules": [broken]})


@pytest.mark.parametrize(
    ("changes", "jobs"),
    [
        ({}, 1),
        ({"enabled": False}, 0),
        ({"event": "add"}, 0),
        ({"note_type": {"id": 6, "name": "Basic"}}, 0),
        ({"note_type": {"id": None, "name": "Basic"}}, 1),
        ({"note_type": {"id": "5", "name": "Basic"}}, 1),  # no number: the name counts
        ({"source_field": "Back"}, 0),
        ({"source_field": "Gone"}, 0),
    ],
)
def test_which_rules_apply(world: World, changes: dict[str, Any], jobs: int) -> None:
    world.config["audio_trigger_rules"] = [rule(**changes)]
    assert world.save() == jobs == len(world.threads)
    world.config["audio_trigger_rules"].append(rule("next"))
    assert world.save() == jobs + 1
    assert len(world.threads) == 1  # which works through all of them


@pytest.mark.parametrize("change", [{}, {"operation": "faster", "parameters": {"speed_step": 1.5}}])
def test_a_file_is_worked_on_once_also_after_a_restart(world: World, change: dict[str, Any], caplog) -> None:
    world.config["audio_trigger_rules"] = [rule(**change)]
    world.save()
    world.work()
    made = world.saved["Front"]
    assert made.endswith(".wav]" if change else ".mp3]") and made != "[sound:a.wav]"
    assert world.published == ["changes"]
    entry = world.state['[7,"r","Front"]']
    assert (entry["status"], f"[sound:{entry['last_handled_field_filename']}]") == ("succeeded", made)
    assert entry["last_error"] is None
    assert abs(datetime.fromisoformat(entry["updated_at"]) - datetime.now(UTC)) < timedelta(minutes=1)
    assert caplog.messages == [f"trigger r: written note 7: replaced audio with {made[7:-1]}"]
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
    assert world.saved["Back"].startswith("<img") and world.saved["Front"].endswith(".mp3]")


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
    entry = world.state['[7,"g","Front"]']
    assert (entry["status"], entry["last_error"]) == (
        "failed",
        "target field 'Back' changed during trigger processing",
    )
    world.during = lambda: None
    world.save()
    world.work()
    assert world.saved["Back"].startswith("<img")


@pytest.mark.parametrize("now", ["another file", "no audio", "no field"])
def test_a_graph_of_audio_that_is_gone_is_not_written(world: World, now: str) -> None:
    world.config["audio_trigger_rules"] = [graph_rule(event="add")]
    world.save("add")
    changed = {"another file": world.clip("b.wav"), "no audio": ""}
    world.during = lambda: world.saved.update(Front=changed[now]) if now in changed else world.saved.clear()
    world.work()
    assert world.saved.get("Back", "old") == "old" and world.published == []
    assert not State(world.artifacts, "/c.anki2").entries


def test_a_failure_is_remembered_with_its_reason(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.error = "Invalid data."
    world.save()
    world.work()
    entry = world.state['[7,"r","Front"]']
    assert entry["status"] == "failed" and "Invalid data." in entry["last_error"]
    assert world.published == []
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


def test_a_field_that_was_removed_since_is_left_alone(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule()]
    world.save()
    del world.saved["Front"]
    world.work()
    assert world.calls == [] and world.published == []


def test_a_rule_changed_while_it_works_starts_again_and_only_the_new_result_counts(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]
    world.save()

    def changed_meanwhile() -> None:
        world.during = lambda: None
        world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 2.0})]
        world.save()

    world.during = changed_meanwhile
    world.work()
    speeds = [step["speed"] for _, params in world.calls for step in params["steps"] if step["op"] == "speed"]
    assert speeds == [1.5, 2.0] and world.published == ["changes"]
    assert world.saved["Front"] == f"[sound:{world.calls[1][1]['output_stem']}.wav]"


def test_two_fields_with_the_same_file_are_each_worked_on(world: World) -> None:
    world.saved["Back"] = "[sound:a.wav]"
    world.config["audio_trigger_rules"] = [rule(), rule("back", source_field="Back")]
    world.save()
    world.work()
    assert [Path(params["source"]).name for _, params in world.calls] == ["a.wav", "a.wav"]
    assert world.saved["Front"].endswith(".mp3]") and world.saved["Back"].endswith(".mp3]")


@pytest.mark.parametrize("graph", [True, False])
def test_another_target_field_is_filled_too(world: World, graph: bool) -> None:
    world.saved["More"] = ""
    if graph:
        made = graph_rule()
    else:
        steps = [{"id": "s", "operation": "faster", "parameters": {}}]
        preset = {"id": "p", "name": "P", "steps": steps, "graph": {"enabled": True, "parameters": GRAPH}}
        world.config["audio_processing_presets"] = [preset]
        made = rule(action_type="preset", operation=None, preset_id="p", target_field="Back")
    for target in ("Back", "More"):
        world.config["audio_trigger_rules"] = [{**made, "target_field": target}]
        world.save()
        world.work()
        assert world.saved[target].startswith("<img")


def test_what_a_rule_does_is_written_as_it_was_in_the_versions_before() -> None:
    """The state on disk holds it: another spelling would do every rule again on every note, after an update."""
    parameters = {"target_format": "mp3", "a": 1}
    (first,) = read_rules({"audio_trigger_rules": [rule(parameters=parameters)]})
    assert first.fingerprint == '["operation",null,"convert",{"a":1,"target_format":"mp3"}]'
    assert State(Path("/x"), "/c.anki2").path.name == f"{hashlib.sha256(b'/c.anki2').hexdigest()[:16]}.json"


def test_a_job_that_goes_wrong_is_logged_and_the_next_one_runs(tmp_path: Path, caplog) -> None:
    world = World(tmp_path)
    world.triggers = Triggers(world.triggers.col, tmp_path, world.threads.append)  # nobody listens to it
    world.config["audio_trigger_rules"] = [rule("bad"), rule("good")]

    def no_update(note: Note) -> str:
        world.triggers.col.update_note = world.update
        raise RuntimeError("the collection is closed")

    world.triggers.col.update_note = no_update
    world.save()
    world.work()
    (error,) = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert error.getMessage() == "trigger bad on note 7 failed"
    assert world.saved["Front"].endswith(".mp3]")


@pytest.mark.parametrize("raw", [None, 5, "rules", {"id": "r"}])
def test_rules_that_are_no_list_are_none(raw: object) -> None:
    assert read_rules({"audio_trigger_rules": raw}) == []


def test_a_preset_that_only_draws_leaves_the_audio_alone() -> None:
    graph = {"enabled": True, "parameters": GRAPH}
    config = {**CONFIG, "audio_processing_presets": [{"id": "p", "name": "P", "steps": [], "graph": graph}]}
    changes = {"action_type": "preset", "operation": None, "preset_id": "p", "target_field": "Back"}
    request = read_rules({**config, "audio_trigger_rules": [rule(**changes)]})[0].request
    assert (request.operation, request.audio_target_field, request.graph_target_field) == ("preset", None, "Back")


def test_only_the_reading_and_writing_of_the_note_has_the_collection_to_itself(world: World) -> None:
    """Anki waits for whoever has it: never for an engine, and nobody saves the note between the two."""
    events: list[str] = []

    def alone(work: Callable[[], Any]) -> Any:
        events.append("alone")
        result = work()
        events.append("done")
        return result

    col = world.triggers.col
    get, update = col.get_note, col.update_note
    col.get_note = lambda note_id: (events.append("read"), get(note_id))[1]
    col.update_note = lambda note: (events.append("write"), update(note))[1]
    world.triggers = Triggers(col, world.artifacts, world.threads.append, alone)
    world.during = lambda: events.append("engine")
    world.config["audio_trigger_rules"] = [rule()]
    assert world.save() == 1
    world.work()
    assert events == ["read", "engine", "alone", "read", "write", "done"]


def test_the_record_of_a_big_collection_is_not_written_anew_for_each_job(tmp_path: Path) -> None:
    """20 ms and 3 MB a job at 10,000 notes, as it was: a line is added, and the next start puts them in place."""
    job = SimpleNamespace(audio="a.mp3", rule=SimpleNamespace(fingerprint="f"), by_toolbar=False)
    state = State(tmp_path, "/c.anki2")
    for number in range(300):
        job.key = f'[{number},"r","Front"]'
        state.done(job, f"{number}.mp3", None)  # type: ignore[arg-type]
    written = [path for path in state.path.parent.iterdir() if path != state.path]
    assert not state.path.exists() and [path.read_text(encoding="utf-8").count("\n") for path in written] == [300]
    state.done(job, None, "it broke")  # type: ignore[arg-type]
    again = State(tmp_path, "/c.anki2")
    assert again.entries == state.entries and len(again.entries) == 300
    assert again.entries[job.key]["last_error"] == "it broke"
    assert json.loads(state.path.read_text(encoding="utf-8")) == state.entries
    assert list(state.path.parent.iterdir()) == [state.path]


def test_a_line_cut_off_by_a_crash_costs_only_itself(tmp_path: Path) -> None:
    job = SimpleNamespace(audio="a.mp3", rule=SimpleNamespace(fingerprint="f"), key='[1,"r","Front"]')
    state = State(tmp_path, "/c.anki2")
    state.done(job, "1.mp3", None)  # type: ignore[arg-type]
    with state.added.open("a", encoding="utf-8") as added:
        added.write('["[2,\\"r\\",\\"Front\\"]", {"status": "succ\n')
    with state.added.open("ab") as added_bytes:
        added_bytes.write(b"\xff\n")
    third = SimpleNamespace(audio="a.mp3", rule=job.rule, key='[3,"r","Front"]')
    state.done(third, "3.mp3", None)  # type: ignore[arg-type]
    again = State(tmp_path, "/c.anki2")
    assert again.entries == state.entries
    again.done(job, "2.mp3", None)  # type: ignore[arg-type]
    assert State(tmp_path, "/c.anki2").entries[job.key]["last_handled_field_filename"] == "2.mp3"


@pytest.mark.parametrize("locked", ["replace", "unlink", "open"])
def test_a_locked_record_stops_no_rule(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, locked: str
) -> None:
    """A virus scanner on Windows may hold a file for a moment. The lines stay for the next start then."""
    world.config["audio_trigger_rules"] = [rule()]
    world.save()
    world.work()
    first = world.saved["Front"]
    world.restart()
    world.saved = {"Front": world.clip("b.wav"), "Back": "old"}

    owner: Any = os if locked == "replace" else Path
    real, folder = getattr(owner, locked), world.artifacts / FOLDER

    def held(path: Path, *args: Any, **kwargs: Any) -> Any:
        if Path(path).parent == folder:
            raise PermissionError(13, "held by another program")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(owner, locked, held)
    world.save()
    world.work()
    assert audio_of(world.saved["Front"]) not in (audio_of(first), "b.wav")
    assert len(world.published) == 2, "the editor hears of the change"
    problem = "what a trigger did is not recorded" if locked == "open" else "the triggers' record stays as it is"
    assert f"{problem}: [Errno 13] held by another program" in caplog.messages
    monkeypatch.undo()
    assert State(world.artifacts, "/c.anki2").entries


def two_rules(world: World) -> None:
    faster = rule("one", operation="faster", parameters={"speed_step": 1.5})
    louder = rule("two", operation="volume_up", parameters={"volume_step_db": 3})
    world.config["audio_trigger_rules"] = [faster, louder]
    world.save()
    world.work()
    assert len(world.calls) == 2


def test_two_rules_on_a_field_leave_each_others_result_alone(world: World) -> None:
    """Every later edit of the note's text made the clip faster and louder once more."""
    two_rules(world)
    made = world.saved["Front"]
    for restarted in (False, True):
        if restarted:
            world.restart()
        world.saved["Back"] = f"text {restarted}"
        world.save()
        world.work()
        assert (world.saved["Front"], len(world.calls)) == (made, 2)


def test_what_the_user_undid_stays_undone(world: World) -> None:
    before = world.saved["Front"]
    two_rules(world)
    world.saved["Front"], world.saved["Back"] = before, "new text"
    world.save()
    world.work()
    assert (world.saved["Front"], len(world.calls)) == (before, 2)
    world.saved["Front"] = world.clip("other.wav")  # a file they do not know
    world.save()
    world.work()
    assert len(world.calls) == 4


def test_a_result_put_back_later_is_not_worked_on_again(world: World) -> None:
    """Also after the rule did, or failed to do, another file in between."""
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]
    world.save()
    world.work()
    made = world.saved["Front"]
    for error in ("", "it broke"):
        world.saved["Front"], world.error = world.clip(f"other{len(error)}.wav"), error
        world.save()
        world.work()
        calls = len(world.calls)
        world.saved["Front"], world.error = made, ""
        world.save()
        world.work()
        assert (world.saved["Front"], len(world.calls)) == (made, calls)
    world.saved["Front"] = "[sound:other8.wav]"  # the one it failed with
    world.save()
    world.work()
    assert len(world.calls) == calls + 1


def test_a_changed_rule_forgets_what_it_did_before(world: World) -> None:
    faster = rule(operation="faster", parameters={"speed_step": 1.5})
    world.config["audio_trigger_rules"] = [faster]
    world.save()
    world.work()
    world.config["audio_trigger_rules"] = [{**faster, "parameters": {"speed_step": 2.0}}]
    for name in ("b.wav", "a.wav"):
        world.saved["Front"] = world.clip(name)
        world.save()
        world.work()
    assert len(world.calls) == 3


@pytest.mark.parametrize("by_preset", [False, True])
def test_a_graph_is_drawn_again_for_a_sound_that_comes_back(world: World, by_preset: bool) -> None:
    """It shows the other sound meanwhile. A rule that changes the sound itself leaves such a one alone."""
    made = graph_rule()
    if by_preset:
        preset = {"id": "p", "name": "P", "steps": [], "graph": {"enabled": True, "parameters": GRAPH}}
        world.config["audio_processing_presets"] = [preset]
        made = rule(action_type="preset", operation=None, preset_id="p", target_field="Back", parameters={})
    world.config["audio_trigger_rules"] = [made]
    for name in ("a.wav", "b.wav", "a.wav"):
        world.saved["Front"] = world.clip(name)
        world.save()
        world.work()
    assert [Path(params["path"]).name for _method, params in world.calls] == ["a.wav", "b.wav", "a.wav"]


def test_a_graph_follows_the_rule_that_changes_its_sound(world: World) -> None:
    faster = rule("two", operation="faster", parameters={"speed_step": 1.5})
    world.config["audio_trigger_rules"] = [graph_rule("one"), faster]
    world.save()
    world.work()
    world.save()
    world.work()
    methods = [method for method, _params in world.calls]
    assert methods == ["svg", "render", "svg"] and world.calls[-1][1]["path"].endswith(audio_of(world.saved["Front"]))


def test_what_the_toolbar_made_is_left_alone_also_later(world: World) -> None:
    """A click on Volume + made the clip faster once more, and the toolbar's Undo was empty."""
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]
    world.save()
    world.work()
    world.saved["Front"] = world.clip("louder.wav")
    world.save(by_toolbar=("louder.wav",))
    world.work()
    assert (audio_of(world.saved["Front"]), len(world.calls)) == ("louder.wav", 1)
    world.restart()
    world.saved["Back"] = "new text"
    world.save()
    world.work()
    assert (audio_of(world.saved["Front"]), len(world.calls)) == ("louder.wav", 1)
    world.saved["Front"] = world.clip("other.wav")
    world.save(by_toolbar=("louder.wav",))
    world.work()
    assert len(world.calls) == 2, "a sound from elsewhere is worked on"


def test_an_earlier_file_of_the_toolbar_put_back_by_hand_is_left_alone(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]
    for name in ("one.wav", "two.wav"):
        world.saved["Front"] = world.clip(name)
        world.save(by_toolbar=(name,))
        world.work()
    world.saved["Front"] = "[sound:one.wav]"
    world.save()
    world.work()
    assert (audio_of(world.saved["Front"]), world.calls) == ("one.wav", [])


def test_a_click_in_the_toolbar_ends_the_work_on_the_sound_before(world: World) -> None:
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]

    def click() -> None:
        world.saved["Front"] = world.clip("louder.wav")
        world.save(by_toolbar=("louder.wav",))

    world.during = click
    world.save()
    world.work()
    assert (audio_of(world.saved["Front"]), len(world.calls)) == ("louder.wav", 1)


@pytest.mark.parametrize("with_steps", [False, True])
def test_a_graph_follows_what_the_toolbar_made(world: World, with_steps: bool) -> None:
    """Else it shows the sound before. A preset that also changes the sound only draws then."""
    if with_steps:
        steps = [{"id": "s", "operation": "faster", "parameters": {"speed_step": 1.5}}]
        preset = {"id": "p", "name": "P", "steps": steps, "graph": {"enabled": True, "parameters": GRAPH}}
        world.config["audio_processing_presets"] = [preset]
        made = rule(action_type="preset", operation=None, preset_id="p", target_field="Back", parameters={})
    else:
        made = graph_rule()
    world.config["audio_trigger_rules"] = [made]
    for _ in range(2):
        world.save(by_toolbar=("a.wav",))
        world.work()
        assert [method for method, _params in world.calls] == ["svg"]
        assert audio_of(world.saved["Front"]) == "a.wav" and world.saved["Back"].startswith("<img")


def test_a_graph_that_failed_leads_to_no_other_step_after_a_restart(world: World) -> None:
    """The preset's steps did not run on what the toolbar made; only the graph is still to come."""
    raw, preset = preset_rule(("faster", {"speed_step": 1.5}), target_field="Back")
    preset["graph"]["enabled"] = True
    world.config |= {"audio_trigger_rules": [raw], "audio_processing_presets": [preset]}
    world.error = "no graph"
    world.save(by_toolbar=("a.wav",))
    world.work()
    world.restart()
    world.error = ""
    world.save()
    world.work()
    assert [method for method, _params in world.calls] == ["svg", "svg"]
    assert audio_of(world.saved["Front"]) == "a.wav" and world.saved["Back"].startswith("<img")


@pytest.mark.parametrize("event", ["add", "edit"])
def test_a_format_the_user_chose_is_not_converted(world: World, event: str) -> None:
    """In the Add window too, and by a rule that knows nothing of this sound yet (SPEC C55)."""
    world.config["audio_trigger_rules"] = [rule(event=event)]
    world.save(event, chosen=("a.wav",))
    world.work()
    assert (audio_of(world.saved["Front"]), world.calls, world.kept) == ("a.wav", [], [])
    assert next(iter(world.state.values()))["last_handled_field_filename"] == "a.wav"
    world.saved["Front"] = world.clip("b.wav")
    world.save(event, chosen=("a.wav",))
    world.work()
    assert (audio_of(world.saved["Front"]) or "").endswith(".mp3")


def test_the_other_rules_and_steps_keep_the_format_the_user_chose(world: World) -> None:
    raw, preset = preset_rule(
        ("faster", {"speed_step": 1.5}), ("convert", {"target_format": "mp3"}), ("reduce_size", {})
    )
    raw["event"] = "add"
    louder = rule("two", event="add", operation="volume_up", parameters={"volume_step_db": 3})
    world.config["audio_trigger_rules"] = [raw, rule("one", event="add"), louder]
    world.config["audio_processing_presets"] = [preset]
    world.save("add", chosen=("a.wav",))
    world.work()
    made = [params["output_stem"] + ".wav" for _method, params in world.calls]
    assert len(made) == 2 and audio_of(world.saved["Front"]) == made[-1]
    assert world.kept == [(name, "mp3") for name in made]


def test_a_rule_that_makes_an_mp3_itself_keeps_no_other_format(world: World) -> None:
    """Reduce Size does not convert for the format's sake, so it works on a chosen WAV as on every other."""
    world.config["audio_trigger_rules"] = [rule("one", event="add"), rule("two", event="add", operation="reduce_size")]
    world.save("add", chosen=("a.wav",))
    world.work()
    assert [params["format"] for _method, params in world.calls] == ["mp3"] and world.kept == []


@pytest.mark.parametrize("graph", [False, True])
@pytest.mark.parametrize("when", ["waiting", "working"])
def test_what_the_toolbar_made_is_known_although_anki_closes_first(world: World, graph: bool, when: str) -> None:
    """The rule's job still waited behind a slow one, and only this Anki knew whose sound it was (SPEC C49)."""
    raw, preset = preset_rule(("faster", {"speed_step": 1.5}), target_field="Back" if graph else None)
    preset["graph"]["enabled"] = graph
    world.config |= {"audio_trigger_rules": [raw], "audio_processing_presets": [preset]}
    world.save(by_toolbar=("a.wav",))
    if when == "working":
        world.during = world.triggers.stop
        world.work()
        world.during = lambda: None
    else:
        world.triggers.stop()
        world.work()
    world.restart()
    world.calls.clear()
    world.save()
    world.work()
    assert [method for method, _params in world.calls] == (["svg"] if graph else [])
    assert audio_of(world.saved["Front"]) == "a.wav"


def test_every_sound_of_the_toolbar_that_waits_is_known_when_anki_closes(world: World) -> None:
    """Also one that the user went on from: they can take it back later."""
    world.config["audio_trigger_rules"] = [rule(operation="faster", parameters={"speed_step": 1.5})]
    for name in ("one.wav", "two.wav"):
        world.saved["Front"] = world.clip(name)
        world.save(by_toolbar=(name,))
    world.triggers.stop()
    world.work()
    world.restart()
    for name in ("two.wav", "one.wav"):
        world.saved["Front"] = f"[sound:{name}]"
        world.save()
        world.work()
    assert (audio_of(world.saved["Front"]), world.calls) == ("one.wav", [])
    world.triggers.stop()  # with nothing left to do


def test_a_graph_that_waited_when_anki_closed_says_so(world: World) -> None:
    raw, preset = preset_rule(("faster", {"speed_step": 1.5}), target_field="Back")
    preset["graph"]["enabled"] = True
    world.config |= {"audio_trigger_rules": [raw], "audio_processing_presets": [preset]}
    world.save(by_toolbar=("a.wav",))
    world.triggers.stop()
    (entry,) = world.state.values()
    assert (entry["status"], entry["last_error"], entry["only_drawn"]) == ("failed", "Anki was closed", "a.wav")


def test_nobody_has_to_listen_for_kept_formats(world: World) -> None:
    col = SimpleNamespace(path="/c.anki2", get_note=world.note, update_note=world.update)
    world.triggers = Triggers(col, world.artifacts, world.threads.append)
    world.config["audio_trigger_rules"] = [
        rule("one", event="add"),
        rule("two", event="add", operation="volume_up", parameters={"volume_step_db": 3}),
    ]
    world.save("add", chosen=("a.wav",))
    world.work()
    assert audio_of(world.saved["Front"]) != "a.wav"


def test_of_two_rules_the_last_one_says_what_the_user_chose_against(world: World) -> None:
    """The toolbar's note is about the format that would come out in the end."""
    last = rule("edit", parameters={"target_format": "mp3"})
    world.config["audio_trigger_rules"] = [rule("add", event="add", parameters={"target_format": "flac"}), last]
    world.save("add", chosen=("a.wav",))
    world.work()
    assert audio_of(world.saved["Front"]) == "a.wav"


def test_what_waits_goes_on_after_the_record_was_changed(world: World) -> None:
    """The original's data comes over from Settings while a rule still works (SPEC C51)."""
    world.config["audio_trigger_rules"] = [rule("one"), graph_rule("two")]
    order: list[str] = []

    def bring() -> None:
        order.append(f"{len(world.calls)} done")
        key = json.dumps([7, "theirs", "Front"], separators=(",", ":"))
        path = State(world.artifacts, "/c.anki2").path
        known = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({key: {"status": "succeeded"}, **known}), encoding="utf-8")

    world.during = lambda: world.triggers.first(bring) if len(world.calls) == 1 else None
    world.save()
    world.work()
    assert order == ["1 done"]
    assert [method for method, _params in world.calls] == ["render", "svg"]
    assert len(world.state) == 3
    world.triggers.first(bring)  # with nothing to do
    world.work()
    assert len(order) == 2


def test_a_record_that_cannot_be_changed_stops_no_rule(world: World, caplog: pytest.LogCaptureFixture) -> None:
    def fail() -> None:
        raise OSError("full")

    world.config["audio_trigger_rules"] = [rule()]
    world.triggers.first(fail)
    world.save()
    world.work()
    assert len(world.calls) == 1
    assert "the change of the triggers' record failed" in caplog.messages
    caplog.clear()


def preset_rule(*steps: tuple[str, dict[str, Any]], **changes: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    chain = [{"id": f"s{i}", "operation": op, "parameters": given} for i, (op, given) in enumerate(steps)]
    preset = {"id": "p", "name": "P", "steps": chain, "graph": {"enabled": False, "parameters": GRAPH}}
    return rule("p", action_type="preset", operation=None, preset_id="p", parameters={}, **changes), preset


def wanted(*rules: dict[str, Any], note_id: int = 7, name: str = "a.wav", **config: Any) -> str | None:
    note = Note(Front="x [sound:a.wav] [sound:b.wav]", Back="[sound:c.wav]")
    note.id = note_id
    return wanted_format(note, "Front", name, {**CONFIG, "audio_trigger_rules": list(rules), **config})


def test_a_convert_rule_says_what_the_toolbar_writes() -> None:
    """SPEC C55."""
    assert wanted(rule()) == "mp3"
    assert wanted() is None
    for other in (
        rule(enabled=False),
        rule(source_field="Back"),
        rule(note_type={"id": 6, "name": "Basic"}),
        rule(parameters={"target_format": "source"}),
        rule(operation="faster", parameters={"speed_step": 1.5}),
        rule(operation="reduce_size", parameters={}),
        graph_rule(),
    ):
        assert wanted(other) is None, other
    assert wanted(rule(), name="b.wav") is None  # rules work on a field's first sound only
    assert wanted(rule("one"), rule("two", parameters={"target_format": "flac"})) == "flac"  # they run in this order
    assert wanted(rule(parameters={}), output_format="m4a") == "m4a"


def test_a_rule_for_new_notes_counts_while_a_note_is_added() -> None:
    adding = rule("add", event="add")
    assert wanted(adding) is None
    assert wanted(adding, note_id=0) == "mp3"
    assert wanted(rule(parameters={"target_format": "flac"}), adding, note_id=0) == "flac"  # it runs after that one
    assert wanted(rule(), note_id=0) == "mp3"


@pytest.mark.parametrize(
    ("steps", "format_"),
    [
        ([("denoise", {}), ("convert", {"target_format": "flac"}), ("faster", {})], "flac"),
        ([("convert", {"target_format": "flac"}), ("reduce_size", {})], "mp3"),
        ([("denoise", {})], None),
    ],
)
def test_a_preset_with_a_convert_step_counts_as_well(steps: list[Any], format_: str | None) -> None:
    raw, preset = preset_rule(*steps)
    assert wanted(raw, audio_processing_presets=[preset]) == format_


def test_formats_chosen_by_hand_are_known_after_a_restart(tmp_path: Path) -> None:
    folder = tmp_path / "user_files"  # not there yet
    chosen = ChosenFormats(folder)
    chosen.add("a.wav", "mp3")
    assert [path.name for path in folder.iterdir()] == ["chosen_formats.jsonl"]  # an update must find it again
    for known in (chosen, ChosenFormats(folder)):
        assert known.keeps("a.wav", "mp3")
        assert not known.keeps("a.wav", "flac")  # the rule was changed since
        assert not known.keeps("b.wav", "mp3")


def test_the_list_of_chosen_formats_survives_damage_and_stays_short(tmp_path: Path) -> None:
    chosen = ChosenFormats(tmp_path)
    for i in range(ChosenFormats.KNOWN * 2 + 1):
        chosen.add(f"{i}.wav", "mp3")
    lines = chosen.path.read_bytes().splitlines()
    chosen.path.write_bytes(b"\n".join([b"\xff", b'["half', *lines, b'["half']))
    again = ChosenFormats(tmp_path)
    last = ChosenFormats.KNOWN * 2
    assert again.keeps(f"{last}.wav", "mp3") and not again.keeps("0.wav", "mp3")
    again.add("new.wav", "mp3")
    assert ChosenFormats(tmp_path).keeps("new.wav", "mp3")
    assert len(chosen.path.read_text(encoding="utf-8").splitlines()) <= ChosenFormats.KNOWN + 1


def test_a_full_disk_does_not_stop_the_edit(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "file").write_text("")
    chosen = ChosenFormats(tmp_path / "file")  # no folder can be made there
    chosen.add("a.wav", "mp3")
    assert chosen.keeps("a.wav", "mp3")
    [message] = caplog.messages
    assert message.startswith("a chosen format is not recorded: [")  # Errno, or WinError
