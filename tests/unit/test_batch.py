"""Batch: the request, what it does to a note, and the run over the notes (F-BAT)."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

import pytest
from snappy_audio_editor.batch import CANCELED, UNDO_LABEL, Report, Request, Tools, process_note, read_request, run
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


def test_what_the_engine_cannot_do_fails_the_note_with_a_code(world: World) -> None:
    front = world.clip("a.mp3")
    world.failures["a.mp3"] = {"code": "AQE-AUDIO-001", "message": "Broken."}
    help_page = "https://ganqqwerty.github.io/anki-audio-tools/errors/"
    result = world.process(FASTER, Front=front)
    assert (result.status, result.message) == ("failed", f"AQE-AUDIO-001: Broken. Help: {help_page}AQE-AUDIO-001/")
    result = world.process(Request("graph", "Front", "Front"), Front=front)
    assert result.message.startswith("AQE-GRAPH-001: Broken.")
    result = world.process(FASTER, Front="[sound:gone.mp3]")
    assert result.status == "failed" and result.message.startswith("AQE-MEDIA-002: media file not found: gone.mp3")
    # A file Compress cannot make smaller is not a failure.
    world.failures["a.mp3"] |= {"message": "Already compact.", "detail": {"unchanged": True}}
    result = world.process(Request("reduce_size", "Front"), Front=front)
    assert (result.status, result.message) == ("skipped", "Already compact.")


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
    assert world.process(request, Front=front).message == "nothing to change"
    request = with_preset(
        world, preset("Two", ("faster", {}), graph=True), audio_target_field="X", graph_target_field="Y"
    )
    assert world.process(request, Front=front, Y="").message == "missing target field 'X'"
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


class Note(dict):
    id = 0


class Collection:
    """Notes in memory, and Anki's undo: 30 steps, and only one of those can be merged into."""

    def __init__(self, **fronts: str) -> None:
        self.notes = {index: {"Front": html} for index, html in enumerate(fronts.values(), 1)}
        self.steps: list[int] = []
        self.entries: list[str] = []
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

    def add_custom_undo_entry(self, label: str) -> int:
        self.entries.append(label)
        return self._step()

    def update_note(self, note: Note) -> None:
        self.notes[note.id] = dict(note)
        self._step()

    def merge_undo_entries(self, target: int) -> str:
        assert target in self.steps, "target undo op not found"
        self.steps = self.steps[: self.steps.index(target) + 1]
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


def test_nothing_written_leaves_no_undo_entry(world: World) -> None:
    col = Collection(a="no audio")
    report = run(col, [1], FASTER, world.tools, lambda: False, lambda *_: None)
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

    def log(line: str, _report: Report) -> None:
        lines.append(line)

    tools = world.tools._replace(call=cancel_during_the_first)
    report = run(col, list(range(1, 10)), FASTER, tools, canceled.is_set, log, workers=workers)
    assert (len(world.calls), report.written, lines[-1]) == (started, started, CANCELED)
    assert report.summary == f"Canceled: {started}/9 notes processed, {started} written, 0 skipped, 0 failures."


def test_canceling_during_the_last_note_is_a_completed_run(world: World) -> None:
    report = run(many(world, 1), [1], FASTER, world.tools, lambda: len(world.calls) > 0, lambda *_: None)
    assert report.summary.startswith("Completed: 1/1")
