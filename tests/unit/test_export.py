"""Export: the request, the plan, the zip and the combined MP3 (F-EXP)."""

from __future__ import annotations

import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from snappy_audio_editor.export import Note, Report, Request, fields_with_audio, read_notes, read_request, run

START = {"mode": "zip", "destination": "/x/a.zip", "fields": [{"name": "Basic", "fields": ["Front"]}]}


class World:
    """A media folder, and an engine that writes what it was asked for."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.media = folder, folder / "media"
        self.media.mkdir()
        self.calls: list[dict[str, Any]] = []
        self.lines: list[str] = []
        self.progress: list[str] = []
        self.cancel_after = 10**6  # files
        self.broken = ""  # the engine can't read this file

    def clips(self, *names: str) -> str:
        for name in names:
            (self.media / name).write_bytes(name.encode())
        return " ".join(f"[sound:{name}]" for name in names)

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert method == "export"
        self.calls.append(params)
        if self.broken and params.get("source", "").endswith(self.broken):
            return {"error": {"code": "AQE-AUDIO-001", "message": "Invalid data."}}
        Path(params["output"]).write_bytes(b"made " + params["make"].encode())
        return {"ok": {}}

    def run(self, notes: list[Note], mode: str = "zip", fields: tuple[str, ...] = ("Front",), **options: Any) -> Report:
        def log(line: str, report: Report) -> None:
            self.lines.append(line)
            self.progress.append(report.progress)

        self.output = self.folder / "to" / ("out.zip" if mode == "zip" else "out.mp3")
        request = Request(mode, self.output, {"Basic": list(fields)}, **options)
        report = run(notes, request, self.media, self.call, lambda: len(self.lines) > self.cancel_after, log)
        left = self.output.parent
        assert not left.exists() or set(left.iterdir()) <= {self.output}  # nothing is left behind, however it ends
        return report


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def note(note_id: int, **fields: str) -> Note:
    return Note(note_id, "Basic", fields)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"mode": "tar"}, "Choose an export mode before starting."),
        ({"destination": " "}, "Choose a destination before starting."),
        ({"fields": []}, "Choose at least one field before starting."),
        ({"fields": [{"name": "Basic", "fields": []}]}, "Choose at least one field before starting."),
        ({"silence_seconds": 10.5}, "Silence between clips must be between 0 and 10 seconds."),
        ({"silence_seconds": float("nan")}, "Silence between clips must be between 0 and 10 seconds."),
    ],
)
def test_request_says_what_is_missing(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        read_request({**START, **change})


def test_request() -> None:
    command = {**START, "mode": "combined_mp3", "silence_seconds": 0.25, "normalize": True}
    assert read_request(command) == Request("combined_mp3", Path("/x/a.zip"), {"Basic": ["Front"]}, 0.25, True)


def test_notes_come_in_the_browsers_order_and_say_which_fields_have_audio() -> None:
    rows = [[1, 10, "a\x1f[sound:a.mp3]"], [2, 20, "[sound:x.txt]\x1f"], [3, 10, "[sound:b.ogg]\x1f"]]
    types = {10: {"name": "Basic", "flds": [{"name": "Front"}, {"name": "Back"}]}}
    types[20] = {"name": "Cloze", "flds": [{"name": "Text"}, {"name": "Extra"}]}
    col = SimpleNamespace(db=SimpleNamespace(all=lambda _sql: rows), models=types)
    notes = list(read_notes(col, [3, 9, 2, 1]))
    assert [n.id for n in notes] == [3, 2, 1]
    assert notes[2] == Note(1, "Basic", {"Front": "a", "Back": "[sound:a.mp3]"})
    assert fields_with_audio(notes) == [{"name": "Basic", "fields": ["Front", "Back"]}]


def test_zip_holds_every_file_once_named_after_its_place(world: World) -> None:
    front = world.clips("a.mp3", "Größe 1.WAV")
    notes = [note(10, Front=front, Back=world.clips("c.ogg")), note(11, Front="[sound:a.mp3]", Back="")]
    report = world.run(notes, fields=("Front", "Back"))
    with zipfile.ZipFile(world.output) as archive:
        assert archive.namelist() == [
            "0001__note-10__Front__001__a.mp3",
            "0002__note-10__Front__002__Gr_e_1.wav",
            "0003__note-10__Back__001__c.ogg",
        ]
        assert archive.read(archive.namelist()[2]) == b"c.ogg"
        assert {info.compress_type for info in archive.infolist()} == {zipfile.ZIP_DEFLATED}
    assert world.calls == []
    assert world.lines[:3] == [
        "Starting audio export.",
        "Skipped note 11, field 'Back': field 'Back' has no supported sound reference",
        "Exported a.mp3 as 0001__note-10__Front__001__a.mp3.",
    ]
    assert world.progress[-1] == "Exported 3/3 audio files. Current audio: c.ogg. Failures: 0."
    assert report.summary == f"Audio export completed. Exported: 3. Skipped: 1. Failures: 0. Output: {world.output}."


def test_normalized_zip_holds_mp3s(world: World) -> None:
    world.run([note(10, Front=world.clips("a.wav"))], normalize=True)
    with zipfile.ZipFile(world.output) as archive:
        assert archive.namelist() == ["0001__note-10__Front__001__a.mp3"]
        assert archive.read(archive.namelist()[0]) == b"made entry"
    assert world.lines[-1] == "Normalized and exported a.wav as 0001__note-10__Front__001__a.mp3."


@pytest.mark.parametrize("normalize", [False, True])
def test_combined_mp3_joins_the_clips(world: World, normalize: bool) -> None:
    notes = [note(10, Front=world.clips("a.mp3", "b.wav"))]
    report = world.run(notes, "combined_mp3", silence_seconds=0.5, normalize=normalize)
    assert world.output.read_bytes() == b"made join"
    clips = world.calls[:2]
    assert [(c["make"], Path(c["source"]).name, c["normalize"]) for c in clips] == [
        ("clip", "a.mp3", normalize),
        ("clip", "b.wav", normalize),
    ]
    assert world.calls[2]["clips"] == [c["output"] for c in clips]
    assert world.calls[2]["silence_seconds"] == 0.5
    assert world.lines[-1] == f"{'Normalized' if normalize else 'Prepared'} b.wav for combined MP3 export."
    assert report.exported == 2


def test_nothing_to_export_writes_nothing(world: World) -> None:
    report = world.run([note(10, Front="[sound:gone.mp3]"), Note(11, "Cloze", {"Text": "[sound:gone.mp3]"})])
    assert not world.output.exists()
    assert world.lines[1:] == ["Failed note 10, field 'Front': media file not found: gone.mp3"]
    assert (report.total, report.failures, report.skipped) == (0, 1, 0)


@pytest.mark.parametrize("mode", ["zip", "combined_mp3"])
def test_a_canceled_export_keeps_the_file_that_was_there(world: World, mode: str) -> None:
    notes = [note(10, Front=world.clips("a.mp3", "b.wav"))]
    world.run(notes, mode)
    before = world.output.read_bytes()
    world.lines.clear()
    world.cancel_after = 1  # the first file's line
    report = world.run(notes, mode)
    assert world.output.read_bytes() == before
    counts = "Exported: 1. Skipped: 0. Failures: 0."
    assert report.summary == f"Audio export canceled after 1/2 audio files. {counts}"


@pytest.mark.parametrize("mode", ["zip", "combined_mp3"])
def test_an_unreadable_file_is_a_failure_and_the_rest_is_exported(world: World, mode: str) -> None:
    world.broken = "b.wav"
    report = world.run([note(10, Front=world.clips("a.mp3", "b.wav", "c.ogg"))], mode, normalize=True)
    assert "Failed note 10, field 'Front': could not export b.wav: Invalid data." in world.lines
    assert world.progress[-1] == "Exported 2/3 audio files. Current audio: c.ogg. Failures: 1."
    warning = "Warning: not every file could be exported; the log says which."
    counts = f"Exported: 2. Skipped: 0. Failures: 1. {warning}"
    assert report.summary == f"Audio export completed. {counts} Output: {world.output}."
    if mode == "zip":
        with zipfile.ZipFile(world.output) as archive:
            assert [name[:4] for name in archive.namelist()] == ["0001", "0003"]
    else:
        assert [Path(clip).name for clip in world.calls[-1]["clips"]] == ["00001.wav", "00003.wav"]


@pytest.mark.parametrize("mode", ["zip", "combined_mp3"])
def test_when_no_file_can_be_read_nothing_is_written(world: World, mode: str) -> None:
    world.broken = "a.mp3"
    report = world.run([note(10, Front=world.clips("a.mp3"))], mode, normalize=True)
    assert not world.output.exists()
    assert (report.exported, report.failures) == (0, 1)
    assert "Output" not in report.summary


def test_files_are_made_side_by_side_and_kept_in_order(tmp_path: Path) -> None:
    world = World(tmp_path)
    together = threading.Barrier(3, timeout=5)
    names = [f"{i}.wav" for i in range(6)]

    def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if params["make"] == "clip":
            together.wait()  # three at once, or this fails
        return world.call(method, params)

    request = Request("combined_mp3", tmp_path / "out.mp3", {"Basic": ["Front"]})
    notes = [note(10, Front=world.clips(*names))]
    lines: list[str] = []
    run(notes, request, world.media, call, lambda: False, lambda line, _: lines.append(line), workers=3)
    assert [line.split()[1] for line in lines[1:]] == names
    assert [Path(clip).name for clip in world.calls[-1]["clips"]] == [f"{i:05d}.wav" for i in range(1, 7)]
