"""Batch: the request, what it does to a note, and the run over the notes (F-BAT)."""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from snappy_audio_editor.batch import (
    CANCELED,
    UNDO_LABEL,
    Report,
    Request,
    Tools,
    process_note,
    read_request,
    replaced_content,
    run,
)
from snappy_audio_editor.errors import EXPLAINED, SITE, coded
from snappy_audio_editor.presets import Preset
from snappy_audio_editor.toolbar import GRAPH_DEFAULTS

CONFIG = json.loads((Path(__file__).parents[2] / "addon/snappy_audio_editor/config.json").read_text(encoding="utf-8"))
GRAPH = CONFIG["audio_processing_presets"][0]["graph"]["parameters"]
FASTER = Request("faster", "Front", parameters={"speed_step": 1.25})


def preset(name: str, *steps: tuple[str, dict[str, Any]], graph: bool = False) -> dict[str, Any]:
    chain = [{"id": f"s{i}", "operation": op, "parameters": p} for i, (op, p) in enumerate(steps)]
    return {"id": name, "name": name, "steps": chain, "graph": {"enabled": graph, "parameters": GRAPH}}


class World:
    """An engine whose every job makes a file, a media folder, and what the tools do with them."""

    def __init__(self, folder: Path, **config: Any) -> None:
        self.media, self.out = folder / "media", folder / "out"
        self.media.mkdir()
        self.out.mkdir()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.failures: dict[str, dict[str, Any]] = {}  # by the source file's name
        self.tools = Tools({**CONFIG, **config}, self.media, self.out, lambda n: folder / n, self.call, self.add_media)

    def clip(self, name: str) -> str:
        (self.media / name).write_bytes(b"clip")
        return f"[sound:{name}]"

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        source = Path(params["source"] if method == "render" else params["path"])
        assert source.is_file()
        if source.name in self.failures:
            return {"error": self.failures[source.name]}
        wanted = "svg" if method == "svg" else params["format"]
        extension = source.suffix[1:] if wanted == "source" else wanted
        output = Path(params["output_dir"]) / f"{params['output_stem']}.{extension}"
        output.write_bytes(b"made")
        return {"ok": {"output": str(output)}}

    def add_media(self, path: Path) -> str:
        (self.media / path.name).write_bytes(path.read_bytes())
        return path.name

    def process(self, request: Request, **fields: str) -> Any:
        result = process_note(7, fields, request, self.tools)
        assert list(self.out.iterdir()) == []  # nothing is left behind, however it ends
        assert result.note_id == 7
        return result


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_transform_replaces_the_first_audio_of_the_source_field(world: World) -> None:
    world.clip("b.mp3")
    html = f"<b>x</b> {world.clip('a.mp3')} [sound:b.mp3]"
    result = world.process(FASTER, Front=html, Back="[sound:b.mp3]")
    old, new = result.fields.pop("Front")
    name = re.fullmatch(r"<b>x</b> \[sound:(a__aqe_\w+\.mp3)\] \[sound:b\.mp3\]", new)
    assert name and (world.media / name[1]).is_file()
    assert (old, result.status, result.message, result.audio) == (
        html,
        "written",
        f"replaced audio with {name[1]}",
        "a.mp3",
    )
    assert result.fields == {}
    assert world.calls[0][1]["steps"][1] == {"op": "speed", "speed": 1.25}


def test_the_saved_output_format_is_the_new_files(tmp_path: Path) -> None:
    world = World(tmp_path, output_format="flac")
    assert world.process(FASTER, Front=world.clip("a.mp3")).message.endswith(".flac")


def test_graph_appends_an_image_to_the_target_field(world: World) -> None:
    request = Request("graph", "Front", "Back")
    result = world.process(request, Front=world.clip("a b.ogg"), Back="old")
    assert re.fullmatch(r'old<br><img src="a_b__aqe_viz_\d{8}_\d{6}_\d{6}\.svg">', result.fields["Back"][1])
    assert result.message.startswith("appended a_b__aqe_viz_")
    assert (
        world.calls[0][0] == "svg"
        and world.calls[0][1]["settings"]["voice_range"] == GRAPH_DEFAULTS["graph_voice_range"]
    )
    assert world.process(request, Front="[sound:a b.ogg]", Back="").fields["Back"][1].startswith("<img ")
    # The same field: after the sound.
    same = world.process(Request("graph", "Front", "Front"), Front="[sound:a b.ogg]")
    assert same.fields["Front"][1].startswith("[sound:a b.ogg]<br><img ")


@pytest.mark.parametrize(
    ("request_", "fields", "message"),
    [
        (FASTER, {"Back": ""}, "missing source field 'Front'"),
        (FASTER, {"Front": "text"}, "source field 'Front' has no supported sound reference"),
        (FASTER, {"Front": "[sound:a.mid]"}, "The first audio reference uses an unsupported format."),
        (Request("graph", "Front", "Image"), {"Front": "[sound:a.mp3]"}, "missing target field 'Image'"),
        (
            Request("convert", "Front", parameters={"target_format": "mp3"}),
            {"Front": "[sound:a.mp3]"},
            "already in MP3 format",
        ),
    ],
)
def test_a_note_it_does_not_fit_is_skipped(world: World, request_: Request, fields: dict, message: str) -> None:
    world.clip("a.mp3")
    result = world.process(request_, **fields)
    assert (result.status, result.message, result.fields, world.calls) == ("skipped", message, {}, [])
    assert result.audio == ("a.mp3" if fields.get("Front") == "[sound:a.mp3]" else "")


def test_what_the_engine_cannot_do_fails_the_note_with_a_code(world: World) -> None:
    front = world.clip("a.mp3")
    world.failures["a.mp3"] = {"code": "AQE-AUDIO-001", "message": "Broken."}
    help_page = "https://ganqqwerty.github.io/anki-audio-tools/errors/"
    result = world.process(FASTER, Front=front)
    assert (result.status, result.message) == ("failed", f"AQE-AUDIO-001: Broken. Help: {help_page}AQE-AUDIO-001/")
    assert result.audio == "a.mp3"
    result = world.process(Request("graph", "Front", "Front"), Front=front)
    assert result.message.startswith("AQE-GRAPH-001: Broken.")
    result = world.process(FASTER, Front="[sound:gone.mp3]")
    assert result.status == "failed" and result.message.startswith("AQE-MEDIA-002: media file not found: gone.mp3")
    assert result.audio == "gone.mp3"
    # No file system takes such a name, and asking for it is an error of its own there.
    assert world.process(FASTER, Front=f"[sound:{'ä' * 150}.mp3]").status == "failed"
    # A file Compress cannot make smaller is not a failure.
    world.failures["a.mp3"] |= {"message": "Already compact.", "detail": {"unchanged": True}}
    result = world.process(Request("reduce_size", "Front"), Front=front)
    assert (result.status, result.message, result.audio) == ("skipped", "Already compact.", "a.mp3")


def with_preset(world: World, raw: dict[str, Any], **targets: str) -> Request:
    world.tools.config["audio_processing_presets"] = [raw]
    command = {"operation": "preset", "source_field": "Front", "preset_id": raw["id"], **targets}
    return read_request(command, world.tools.config)


def test_a_preset_writes_the_audio_and_the_graph_into_their_own_target_fields(
    world: World,
) -> None:
    raw = preset("Both", ("faster", {}), ("convert", {"target_format": "wav"}), graph=True)
    request = with_preset(world, raw, audio_target_field="Back", graph_target_field="Image")
    result = world.process(request, Front=f"hi {world.clip('a.mp3')}", Back="old", Image="i")
    assert [method for method, _ in world.calls] == ["render", "render", "svg"]
    drawn = world.calls[2][1]
    assert Path(drawn["path"]).name == f"{world.calls[1][1]['output_stem']}.wav"  # the graph is of the new audio
    assert drawn["settings"] == {key.removeprefix("graph_"): value for key, value in GRAPH.items()}
    assert re.fullmatch(r"hi \[sound:a__aqe_\w+\.wav\]", result.fields["Back"][1]) and result.fields["Back"][0] == "old"
    assert re.fullmatch(r'i<br><img src="a_aqe_\w+__aqe_viz_\w+\.svg">', result.fields["Image"][1])
    assert (result.status, result.message, "Front" in result.fields) == ("written", "ran preset Both", False)
    # Both into one field: the image follows the new audio, and the field's own content is what it held before.
    request = request._replace(graph_target_field="Back")
    old, new = world.process(request, Front="[sound:a.mp3]", Back="old").fields["Back"]
    assert old == "old" and re.fullmatch(r'\[sound:a__aqe_\w+\.wav\]<br><img src="\w+\.svg">', new)


def test_a_preset_that_cannot_change_the_note_leaves_no_file_behind(
    world: World,
) -> None:
    front = world.clip("a.wav")
    request = with_preset(world, preset("Same", ("convert", {"target_format": "wav"})), audio_target_field="Front")
    result = world.process(request, Front=front)
    assert (result.status, result.message) == ("skipped", "nothing to change")
    request = with_preset(
        world, preset("Two", ("faster", {}), graph=True), audio_target_field="X", graph_target_field="Y"
    )
    result = world.process(request, Front=front, Y="")
    assert (result.status, result.message) == ("skipped", "missing target field 'X'")
    assert world.process(request, Front=front, X="").message == "missing target field 'Y'"
    before = set(world.media.iterdir())
    calls = world.call

    def no_graph(method: str, params: dict[str, Any]) -> dict[str, Any]:
        return calls(method, params) if method == "render" else {"error": {"message": "No graph."}}

    world.tools = world.tools._replace(call=no_graph)
    result = world.process(request, Front=front, X="", Y="")
    assert result.message.startswith("AQE-AUDIO-001: No graph.") and set(world.media.iterdir()) == before


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ({"operation": "pitch_hum"}, "Unsupported batch operation: pitch_hum"),
        ({"operation": "faster", "source_field": ""}, "Choose a source field before starting."),
        ({"operation": "graph"}, "Choose a target field before starting."),
        ({"operation": "preset"}, "Choose a preset before starting."),
        ({"operation": "preset", "preset_id": "x"}, "Selected preset is unavailable."),
        ({"operation": "preset", "preset_id": "P"}, "Choose an audio target field before starting."),
        (
            {"operation": "preset", "preset_id": "P", "audio_target_field": "a"},
            "Choose a graph target field before starting.",
        ),
    ],
)
def test_an_incomplete_request_says_what_to_choose(command: dict[str, Any], message: str) -> None:
    config = {"audio_processing_presets": [preset("P", ("faster", {}), graph=True)]}
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        read_request({"source_field": "Front", **command}, config)


def test_what_the_dialog_sent_is_what_runs() -> None:
    config = {"audio_processing_presets": [preset("P", ("faster", {}), graph=True)]}
    command = {"operation": "faster", "source_field": "Front", "target_field": "Back"}
    parameters = {"speed_step": 2.0}
    assert read_request({**command, "parameters": parameters}, config) == Request("faster", "Front", None, parameters)
    assert read_request(command, config) == Request("faster", "Front", None, {})
    assert read_request({**command, "operation": "graph"}, config) == Request("graph", "Front", "Back", {})
    targets: dict[str, Any] = {"audio_target_field": "a", "graph_target_field": "g"}
    request = read_request({**command, "operation": "preset", "preset_id": "P", **targets}, config)
    assert request.preset is not None and request.preset.name == "P"
    assert request == Request("preset", "Front", preset=request.preset, **targets)


def test_a_preset_with_only_a_graph_fails_with_the_graphs_code(world: World) -> None:
    front = world.clip("a.mp3")
    world.failures["a.mp3"] = {"message": "Broken."}
    request = with_preset(world, preset("Graph", graph=True), graph_target_field="Image")
    result = world.process(request, Front=front, Image="")
    assert result.message.startswith("AQE-GRAPH-001: Broken.") and result.audio == "a.mp3"


def test_a_preset_without_a_graph_needs_no_use_for_the_graphs_field(world: World) -> None:
    targets = {"audio_target_field": "Back", "graph_target_field": "Image"}
    request = with_preset(world, preset("Fast", ("faster", {})), **targets)
    result = world.process(request, Front=world.clip("a.mp3"), Back="", Image="i")
    assert (result.status, list(result.fields)) == ("written", ["Back"])


def test_a_preset_whose_second_step_fails_says_why(world: World) -> None:
    front, call = world.clip("a.mp3"), world.call
    request = with_preset(world, preset("Two", ("faster", {}), ("faster", {})), audio_target_field="Front")

    def second_fails(method: str, params: dict[str, Any]) -> dict[str, Any]:
        return {"error": {"message": "Disk full."}} if world.calls else call(method, params)

    world.tools = world.tools._replace(call=second_fails)
    assert world.process(request, Front=front).message.startswith("AQE-AUDIO-001: Disk full.")


@pytest.mark.parametrize("in_a_preset", [False, True])
def test_shorten_pauses_keeps_its_stages_in_the_artifacts_folder(world: World, in_a_preset: bool) -> None:
    request = Request("remove_pauses", "Front")
    if in_a_preset:
        request = with_preset(world, preset("Cut", ("remove_pauses", {})), audio_target_field="Front")
    assert world.process(request, Front=world.clip("a.mp3")).status == "written"
    artifacts = world.calls[0][1]["steps"][0]["artifacts"]
    assert Path(artifacts["dir"]).parent == world.out.parent


def test_a_new_file_that_was_moved_into_the_media_folder_is_no_problem(world: World) -> None:
    def moved(path: Path) -> str:
        return path.rename(world.media / path.name).name

    world.tools = world.tools._replace(add_media=moved)
    assert world.process(FASTER, Front=world.clip("a.mp3")).status == "written"
    request = with_preset(world, preset("Fast", ("faster", {})), audio_target_field="Front")
    assert world.process(request, Front="[sound:a.mp3]").status == "written"


def test_a_file_held_by_another_program_does_not_fail_the_note(world: World, held_files: None) -> None:
    fields = {"Front": world.clip("a.mp3")}
    assert process_note(7, fields, FASTER, world.tools).status == "written"
    request = with_preset(world, preset("Fast", ("faster", {}), ("slower", {})), audio_target_field="Front")
    assert process_note(7, fields, request, world.tools).status == "written"


class Note(dict):
    id = 0


class Collection:
    """Notes in memory, and Anki's undo: 30 steps, and only one of those can be merged into."""

    def __init__(self, **fronts: str) -> None:
        self.notes = {index: {"Front": html} for index, html in enumerate(fronts.values(), 1)}
        self.steps: list[int] = []
        self.entries: list[str] = []
        self.names: dict[int, str] = {}
        self.next = 0

    def get_note(self, note_id: int) -> Note:
        if note_id not in self.notes:
            raise KeyError("no such note")
        note = Note(self.notes[note_id])
        note.id = note_id
        return note

    def _step(self) -> int:
        self.next += 1
        self.steps = [*self.steps, self.next][-30:]
        return self.next

    @property
    def left(self) -> list[str]:
        """What can still be undone by itself."""
        return [self.names.get(step, "") for step in self.steps]

    def undo_status(self) -> SimpleNamespace:
        return SimpleNamespace(last_step=self.steps[-1] if self.steps else 0)

    def add_custom_undo_entry(self, label: str) -> int:
        self.entries.append(label)
        step = self._step()
        self.names[step] = label
        return step

    def update_note(self, note: Note) -> str:
        self.notes[note.id] = dict(note)
        self._step()
        return "changes"

    def merge_undo_entries(self, target: int) -> str:
        if target not in self.steps:
            raise RuntimeError("target undo op not found")
        self.steps = self.steps[: self.steps.index(target) + 1]
        self.next = target  # Anki gives the next step the next number again
        return "changes"


def many(world: World, count: int) -> Collection:
    return Collection(**{f"n{i}": world.clip(f"{i}.mp3") for i in range(1, count + 1)})


@pytest.mark.parametrize("workers", [1, 4])
def test_a_long_run_writes_every_note_in_order_as_one_undo_entry(world: World, workers: int) -> None:
    col, lines = many(world, 80), []
    report = run(
        col, list(range(1, 81)), FASTER, world.tools, lambda: False, lambda line, _: lines.append(line), workers=workers
    )
    assert (report.processed, report.written, report.failures) == (80, 80, 0)
    assert col.entries == [UNDO_LABEL] and len(col.steps) == 1 and report.changes == "changes"
    assert lines[0] == (
        "Starting batch: 80 notes, operation='faster', source='Front', target=None, parameters=speed_step=1.25."
    )
    assert [int(re.findall(r"WROTE note (\d+) \(\d+\.mp3\): replaced", line)[0]) for line in lines[1:]] == [
        *range(1, 81)
    ]
    assert report.summary == "Completed: 80/80 notes processed, 80 written, 0 skipped, 0 failures."
    assert report.progress == "Processed 80/80 notes. Current audio: 80.mp3. Failures: 0."


def test_a_field_changed_during_the_run_stays_as_it_is_now(world: World) -> None:
    col = many(world, 2)
    call = world.call

    def edited_meanwhile(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if params["source"].endswith("1.mp3"):
            col.notes[1]["Front"] = "mine"
        return call(method, params)

    lines: list[str] = []
    tools = world.tools._replace(call=edited_meanwhile)
    report = run(col, [1, 9, 2], FASTER, tools, lambda: False, lambda line, _: lines.append(line))
    assert col.notes[1]["Front"] == "mine" and "__aqe_" in col.notes[2]["Front"]
    assert "FAIL note 1 (1.mp3): AQE-BATCH-001: target field 'Front' changed during batch processing" in lines[1]
    assert lines[2].startswith("FAIL note 9: AQE-BATCH-001: 'no such note'")
    assert (report.written, report.failures) == (1, 2)


def replacing(world: World, *backs: str | None, **request: str) -> Any:
    """What a preset that puts its audio into Back would replace, in notes with a sound each and these Backs."""
    col = many(world, len(backs))
    for note, back in zip(col.notes.values(), backs, strict=True):
        if back is not None:
            note["Back"] = back
    wanted = with_preset(world, preset("Fast", ("faster", {})), **{"audio_target_field": "Back", **request})
    return replaced_content(col, [99, *col.notes], wanted, world.tools, lambda: False)


def test_a_run_says_first_what_it_would_replace(world: World) -> None:
    found = replacing(world, "", "der <b>Vertrag</b>&amp;Co<br>", "[sound:old.mp3]", None, "<br>&nbsp;<div></div>")
    assert (found.field, found.notes, found.example) == ("Back", 2, "der Vertrag&Co")


@pytest.mark.parametrize(
    ("content", "shown"),
    [
        ("[sound:old.mp3]", "[sound:old.mp3]"),
        ('<img src="cat&amp;dog.jpg">', "cat&dog.jpg"),
        ("<img alt='' src='a cat.jpg'>", "a cat.jpg"),
        ("<img src=cat.jpg alt=x>", "cat.jpg"),
        ('<img src="">', '<img src="">'),
        ("one<div>two</div>", "one two"),
        ("y" * 60, "y" * 60),
        ("x" * 200, "x" * 59 + "…"),
        ("<video src=a.mp4></video>", "<video src=a.mp4></video>"),
        ("&lt;b&gt;", "<b>"),
    ],
)
def test_the_example_is_what_the_user_sees_in_the_field(world: World, content: str, shown: str) -> None:
    assert replacing(world, content).example == shown


def test_nothing_is_replaced_where_nothing_would_be_lost_or_written(world: World) -> None:
    assert replacing(world, "", "<br>", None) is None
    assert replacing(world, "word", audio_target_field="Front") is None  # the sound is only exchanged
    col = many(world, 5)
    col.notes[5] = {"Front": "[sound:a.mid]", "Back": "word"}
    col.notes[1] = {"Front": "no sound", "Back": "word"}
    col.notes[2] = {"Front": "[sound:gone.mp3]", "Back": "word"}
    col.notes[3]["Back"] = col.notes[3]["Front"]  # all of it comes back, with the new sound
    col.notes[4] = {"Back": "word"}  # another note type
    request = with_preset(world, preset("Fast", ("faster", {})), audio_target_field="Back")
    assert replaced_content(col, list(col.notes), request, world.tools, lambda: False) is None
    only_graph = with_preset(world, preset("Look", graph=True), graph_target_field="Back", audio_target_field="Back")
    many_words = many(world, 1)
    many_words.notes[1]["Back"] = "word"
    assert replaced_content(many_words, [1], only_graph, world.tools, lambda: False) is None  # it is added
    assert replaced_content(many_words, [1], FASTER, world.tools, lambda: False) is None


def test_looking_for_what_is_replaced_can_be_canceled(world: World) -> None:
    col = many(world, 3)
    for note in col.notes.values():
        note["Back"] = "word"
    request = with_preset(world, preset("Fast", ("faster", {})), audio_target_field="Back")
    assert replaced_content(col, [1, 2, 3], request, world.tools, lambda: True) is None


def test_nothing_written_leaves_no_undo_entry(world: World) -> None:
    col, lines = Collection(a="no audio"), []
    report = run(col, [1], FASTER, world.tools, lambda: False, lambda *line: lines.append(line))
    assert lines[1] == ("SKIP note 1: source field 'Front' has no supported sound reference", report)
    assert (report.skipped, col.entries, report.changes) == (1, [], None)
    assert report.progress == "Processed 1/1 notes. Current audio: no audio. Failures: 0."


@pytest.mark.parametrize(("workers", "started"), [(1, 1), (3, 3)])
def test_cancel_finishes_what_is_under_way_and_starts_no_other_note(world: World, workers: int, started: int) -> None:
    col, lines, canceled = many(world, 9), [], threading.Event()
    call, at_work = world.call, threading.Barrier(workers)

    def cancel_during_the_first(method: str, params: dict[str, Any]) -> dict[str, Any]:
        at_work.wait(5)
        canceled.set()
        return call(method, params)

    def log(line: str, report: Report) -> None:
        assert report.total == 9  # the window shows its counts beside every line
        lines.append(line)

    tools = world.tools._replace(call=cancel_during_the_first)
    report = run(col, list(range(1, 10)), FASTER, tools, canceled.is_set, log, workers=workers)
    assert (len(world.calls), report.written, lines[-1]) == (started, started, CANCELED)
    assert report.summary == f"Canceled: {started}/9 notes processed, {started} written, 0 skipped, 0 failures."


def test_canceling_during_the_last_note_is_a_completed_run(world: World) -> None:
    report = run(many(world, 1), [1], FASTER, world.tools, lambda: len(world.calls) > 0, lambda *_: None)
    assert report.summary.startswith("Completed: 1/1")


def test_an_error_of_ankis_without_a_text_gets_one(world: World) -> None:
    col, lines = many(world, 1), []

    def fail(_: Any) -> None:
        raise RuntimeError

    col.update_note = fail  # type: ignore[method-assign]
    run(col, [1], FASTER, world.tools, lambda: False, lambda line, _: lines.append(line))
    col.get_note = fail  # type: ignore[method-assign, assignment]
    run(col, [1], FASTER, world.tools, lambda: False, lambda line, _: lines.append(line))
    assert lines[1].startswith("FAIL note 1 (1.mp3): AQE-BATCH-001: failed to update target field 'Front' Help: ")
    assert lines[3].startswith("FAIL note 1: AQE-BATCH-001: note load failed Help: ")


PAUSES = {"pause_aggressiveness": "gentle", "pause_detection_algorithm": "silero_vad", "pause_threshold": 0.5}


@pytest.mark.parametrize(
    ("request_", "shown"),
    [
        (
            Request("slower", "F", None, {"speed_step": 1.5}),
            "'slower', source='F', target=None, parameters=speed_step=1.5",
        ),
        (
            Request("volume_up", "F", None, {"volume_step_db": 3}),
            "'volume_up', source='F', target=None, parameters=volume_step_db=3",
        ),
        (
            Request("volume_down", "F", None, {"volume_step_db": 3}),
            "'volume_down', source='F', target=None, parameters=volume_step_db=3",
        ),
        (
            Request("remove_pauses", "F", None, PAUSES),
            "'remove_pauses', source='F', target=None, "
            "parameters=pause_aggressiveness=gentle, pause_detection_algorithm=silero_vad",
        ),
        (Request("graph", "F", "Back"), "'graph', source='F', target='Back', parameters=defaults"),
        (
            Request("preset", "F", preset=Preset("p", "P", (), None), audio_target_field="A"),
            "'preset', source='F', target=None, parameters=preset='P', audio_target_field='A'",
        ),
        (
            Request("preset", "F", preset=Preset("p", "P", (), None), graph_target_field="G"),
            "'preset', source='F', target=None, parameters=preset='P', graph_target_field='G'",
        ),
    ],
)
def test_the_log_starts_with_what_runs(world: World, request_: Request, shown: str) -> None:
    lines: list[str] = []
    run(Collection(), [], request_, world.tools, lambda: False, lambda line, _: lines.append(line))
    assert lines == [f"Starting batch: 0 notes, operation={shown}."]


@pytest.mark.parametrize("while_working", [True, False])
def test_what_others_add_during_a_run_is_not_undone_with_it(world: World, while_working: bool) -> None:
    """An add-on such as AnkiConnect can add notes behind the dialog. Merged into the run, one Undo deleted them."""
    col, call = many(world, 3), world.call

    def other() -> None:
        col.add_custom_undo_entry("Add Note")

    def working(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if while_working and params["source"].endswith("2.mp3"):
            other()
        return call(method, params)

    if not while_working:  # between our look and our write
        update = col.update_note

        def interrupted(note: Note) -> Any:
            if note.id == 2:
                other()
            return update(note)

        col.update_note = interrupted  # type: ignore[method-assign]
    report = run(col, [1, 2, 3], FASTER, world.tools._replace(call=working), lambda: False, lambda *_: None)
    assert (report.written, report.failures) == (3, 0)
    assert "Add Note" in col.left and report.changes is not None


def test_a_run_is_a_step_of_its_own_behind_the_first_one(world: World) -> None:
    col = many(world, 1)
    col.add_custom_undo_entry("Add Note")
    run(col, [1], FASTER, world.tools, lambda: False, lambda *_: None)
    assert col.left == ["Add Note", UNDO_LABEL]


def test_a_history_cleared_while_a_note_is_written_costs_only_the_common_step(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    col = many(world, 1)
    update = col.update_note

    def cleared(note: Note) -> Any:
        col.steps.clear()
        return update(note)

    col.update_note = cleared  # type: ignore[method-assign]
    report = run(col, [1], FASTER, world.tools, lambda: False, lambda *_: None)
    assert (report.written, report.changes) == (1, "changes")
    assert "the note is a step of its own for Undo: target undo op not found" in caplog.messages


def test_a_run_goes_on_when_the_undo_history_is_cleared(world: World) -> None:
    """Any direct change of the collection's database by another add-on does that."""
    col, call = many(world, 3), world.call

    def working(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if params["source"].endswith("2.mp3"):
            col.steps.clear()
        return call(method, params)

    report = run(col, [1, 2, 3], FASTER, world.tools._replace(call=working), lambda: False, lambda *_: None)
    assert (report.written, report.failures, report.changes) == (3, 0, "changes")


def test_an_error_names_only_a_page_that_exists() -> None:
    assert coded("AQE-BATCH-001", "No.") == "AQE-BATCH-001: No. Help: " + SITE + "errors/AQE-BATCH-001/"
    assert coded("AQE-RUNTIME-005", "No.") == "AQE-RUNTIME-005: No."
    links = (Path(__file__).parents[2] / "ui/src/editor/links.ts").read_text(encoding="utf-8")
    page_codes = re.search(r"/\^AQE-\((.*)\)\$/", links)
    assert page_codes is not None
    assert all(re.fullmatch(page_codes[1], code) for code in EXPLAINED.split())
