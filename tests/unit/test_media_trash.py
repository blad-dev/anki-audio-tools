"""Files on their way to the trash of Anki's media. Windows moves none that another program reads just now, and Anki's
media server reads a recording for as long as a page still loads it."""

from __future__ import annotations

from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from anki.errors import BackendIOError

from addon.snappy_audio_editor import media_trash


class Anki:
    """Its main window, with a media folder; a file goes once it was asked for ``held[name]`` times in vain."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.trash = folder / "media", folder / "media.trash"
        self.folder.mkdir()
        self.trash.mkdir()
        self.held: dict[str, int] = {}
        self.used: set[str] = set()
        self.pauses: list[int] = []
        self.meanwhile: Any = None
        media = SimpleNamespace(dir=lambda: str(self.folder), trash_files=self.trash_files)
        self.col: Any = SimpleNamespace(media=media, find_notes=lambda query: [1] if query[1:-1] in self.used else [])
        self.taskman = SimpleNamespace(run_in_background=self.run)
        self.progress = SimpleNamespace(single_shot=self.later)

    def add(self, *names: str) -> None:
        for name in names:
            (self.folder / name).write_bytes(b"voice")

    def names(self) -> list[str]:
        return sorted(path.name for path in self.folder.iterdir())

    def trash_files(self, names: list[str]) -> None:
        """As Anki's ``remove_files``: it ends at the first file that is not there."""
        for name in names:
            if not (self.folder / name).exists():
                return
            if self.held.get(name, 0) > 0:
                self.held[name] -= 1
                raise BackendIOError(f"cannot move {name}", None, None, None)
            (self.folder / name).rename(self.trash / name)

    def run(self, task: Any, on_done: Any) -> None:
        future: Future[Any] = Future()
        try:
            future.set_result(task())
        except Exception as error:
            future.set_exception(error)
        on_done(future)

    def later(self, ms: int, func: Any) -> None:
        self.pauses.append(ms)
        if self.meanwhile is not None:
            self.meanwhile()
        if self.col is not None:
            func()


@pytest.fixture
def anki(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Anki:
    window = Anki(tmp_path)
    monkeypatch.setattr(media_trash, "mw", window)
    return window


def moved(names: list[str], **options: Any) -> list[object]:
    """What ``move`` says at its end: a number of files, or the error."""
    said: list[object] = []
    media_trash.move(names, done=said.append, failed=said.append, **options)
    return said


def test_files_go_at_once(anki: Anki) -> None:
    anki.add("a.wav", "b.wav", "c.wav")
    assert moved(["a.wav", "b.wav"]) == [2]
    assert anki.names() == ["c.wav"] and not anki.pauses


def test_a_file_that_is_still_read_goes_a_moment_later(anki: Anki) -> None:
    anki.add("a.wav", "b.wav", "c.wav")
    anki.held = {"a.wav": 2}
    assert moved(["a.wav", "b.wav", "c.wav"]) == [3]
    assert anki.names() == []
    assert anki.pauses == list(media_trash.PAUSES_MS[:2])


def test_the_others_do_not_wait_for_it(anki: Anki) -> None:
    anki.add("a.wav", "b.wav")
    anki.held = {"a.wav": 1}
    seen: list[list[str]] = []
    anki.meanwhile = lambda: seen.append(anki.names())
    moved(["a.wav", "b.wav"])
    assert seen == [["a.wav"]]


def test_a_file_that_never_goes_is_told_once(anki: Anki) -> None:
    anki.add("a.wav", "b.wav")
    anki.held = {"a.wav": 99}
    [error] = moved(["a.wav", "b.wav"])
    assert isinstance(error, BackendIOError) and str(error) == "cannot move a.wav"
    assert anki.names() == ["a.wav"]
    assert anki.pauses == list(media_trash.PAUSES_MS)


def test_a_missing_file_keeps_no_other_back_and_is_not_counted(anki: Anki) -> None:
    anki.add("b.wav")
    assert moved(["a.wav", "b.wav"]) == [1]
    assert anki.names() == []


def test_a_file_that_a_note_uses_stays_where_that_is_asked(anki: Anki) -> None:
    anki.add("a.wav", "b.wav")
    anki.used = {"a.wav"}
    assert moved(["a.wav", "b.wav"], used_stay=True) == [1]
    assert anki.names() == ["a.wav"]
    assert moved(["a.wav"]) == [1]


def test_a_file_that_came_into_a_note_meanwhile_stays(anki: Anki) -> None:
    anki.add("a.wav")
    anki.held = {"a.wav": 1}
    anki.meanwhile = lambda: anki.used.add("a.wav")
    assert moved(["a.wav"]) == [0]
    assert anki.names() == ["a.wav"]


def test_nothing_goes_on_once_anki_has_closed_the_collection(anki: Anki) -> None:
    anki.add("a.wav")
    anki.held = {"a.wav": 1}
    anki.meanwhile = lambda: setattr(anki, "col", None)
    assert moved(["a.wav"]) == []
    assert moved(["a.wav"]) == []
    assert anki.names() == ["a.wav"]


def test_another_error_is_told_at_once(anki: Anki) -> None:
    def broken(_query: str) -> list[int]:
        raise ValueError("broken")

    anki.col.find_notes = broken
    [error] = moved(["a.wav"], used_stay=True)
    assert isinstance(error, ValueError) and not anki.pauses


def test_without_someone_to_tell_the_log_has_it(anki: Anki, caplog: pytest.LogCaptureFixture) -> None:
    anki.add("a.wav")
    anki.held = {"a.wav": 99}
    media_trash.move(["a.wav"])
    assert [(record.levelname, record.getMessage()) for record in caplog.records] == [
        ("WARNING", "not moved to the trash of Anki's media: cannot move a.wav")
    ]
