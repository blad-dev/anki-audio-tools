"""When the engine is fetched, repaired or installed from a file (F-RUN-01, SPEC §7)."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest
from snappy_audio_editor import engine_install, engine_setup
from snappy_audio_editor.engine_install import InstallError, StoppedError
from snappy_audio_editor.engine_setup import EngineSetup

from tests.fake_server import Answer, FakeServer, file, reply, silent, until, use_proxy
from tests.unit.test_engine_install import make_zip


class FakeEngine:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.state, self.after_start = "missing", "ready"

    def start(self) -> None:
        self.calls.append("start")
        self.state = self.after_start

    def halt(self) -> None:
        self.calls.append("halt")
        self.state = "missing"


class World:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.engine, self.notes, self.outcomes = FakeEngine(), [], []
        self.binary = tmp_path / "engine" / "2-x" / "snappy-engine"
        self.whole = False
        lock = tmp_path / "engine.lock.json"
        lock.write_text(json.dumps({"packs": {"x": {"url": "u", "size": 1, "sha256": "s"}}}))
        self.setup = EngineSetup(
            self.binary, lock, "x", engine=lambda: self.engine, on_note=self.notes.append, retry_seconds=(0.01,)
        )
        monkeypatch.setattr(engine_setup, "install", self.install)
        monkeypatch.setattr(engine_setup, "intact", lambda folder: self.whole)

    def install(self, pack, folder, tell, *, file=None, swapping, stopped) -> None:
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            raise outcome(stopped)
        for percent in (0, 40, 100):
            tell(percent)
        with swapping():
            self.binary.parent.mkdir(parents=True, exist_ok=True)
            self.binary.write_text("engine" if file is None else file.name)


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    return World(tmp_path, monkeypatch)


def test_an_installed_engine_needs_nothing(world) -> None:
    world.binary.parent.mkdir(parents=True)
    world.binary.write_text("x")
    assert world.setup.ensure() and world.setup.note == "" and world.notes == [] and world.engine.calls == []


def test_a_missing_engine_is_fetched_and_older_ones_go(world) -> None:
    older = world.binary.parents[1] / "1-x"
    older.mkdir(parents=True)
    assert not world.setup.ensure()
    until(lambda: not older.exists())
    assert world.notes == [
        "Downloading audio engine… 0%",
        "Downloading audio engine… 40%",
        "Downloading audio engine… 100%",
        "",
    ]
    assert world.engine.state == "ready" and world.setup.note == ""


def test_without_a_connection_it_says_so_and_goes_on_trying(world) -> None:
    world.outcomes = [lambda stopped: InstallError("no network")] * 2
    world.setup.ensure()
    until(lambda: world.engine.state == "ready")
    assert "no network" in world.notes and world.notes[-1] == ""


def test_the_older_engine_stays_while_the_new_one_does_not_start(world) -> None:
    older = world.binary.parents[1] / "1-x"
    older.mkdir(parents=True)
    world.engine.after_start = "failed"
    with pytest.raises(InstallError, match="does not start"):
        world.setup.repair(lambda percent, text: None)
    assert older.exists()


def test_repair_leaves_a_whole_engine_and_replaces_a_damaged_one(world) -> None:
    world.binary.parent.mkdir(parents=True)
    world.binary.write_text("damaged")
    told = []
    assert "installed" in world.setup.repair(lambda *step: told.append(step)) and world.binary.read_text() == "engine"
    assert "halt" in world.engine.calls and (40, "Downloading audio engine… 40%") in told
    world.whole, world.engine.calls = True, []
    assert "no damaged files" in world.setup.repair(lambda *step: None) and "halt" not in world.engine.calls


def test_the_users_file_ends_a_running_download(world, tmp_path) -> None:
    begun = threading.Event()

    ended = threading.Event()

    def slow(stopped) -> Exception:
        begun.set()
        until(world.binary.exists)  # the file does not wait for a download that hangs
        until(stopped)
        ended.set()
        return StoppedError()

    world.outcomes = [slow]
    world.setup.ensure()
    assert begun.wait(5)
    assert "installed" in world.setup.from_file(tmp_path / "mine.zip", lambda *step: None)
    assert ended.wait(5) and world.binary.read_text() == "mine.zip" and world.setup.note == ""


def test_a_wrong_file_changes_nothing(world, tmp_path) -> None:
    world.binary.parent.mkdir(parents=True)
    world.binary.write_text("good")
    world.outcomes = [lambda stopped: InstallError("not the audio engine")]
    with pytest.raises(InstallError):
        world.setup.from_file(tmp_path / "wrong.zip", lambda *step: None)
    assert world.binary.read_text() == "good" and world.engine.calls == []


def test_the_lock_is_for_this_version() -> None:
    folder = Path(engine_install.__file__).parent
    version = json.loads((folder / "engine.lock.json").read_text())["version"]
    assert f'ENGINE_VERSION = "{version}"' in (folder / "runtime.py").read_text()


class Release:
    """The real installer and a web server: ``answers`` come first, then the pack."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *answers: Answer) -> None:
        use_proxy(monkeypatch, None)
        data = make_zip(tmp_path / "made.zip", {"snappy-engine": bytes(range(256)) * 1000})
        self.server, self.engine = FakeServer(*answers, file(data)), FakeEngine()
        self.notes: list[str] = []
        entry = {"url": f"{self.server.url}/x.zip", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        (tmp_path / "lock.json").write_text(json.dumps({"packs": {"x": entry}}))
        self.binary = tmp_path / "engine" / "2-x" / "snappy-engine"
        self.setup = EngineSetup(
            self.binary,
            tmp_path / "lock.json",
            "x",
            engine=lambda: self.engine,
            on_note=self.notes.append,
            retry_seconds=(0.01,),
        )


@pytest.fixture
def release(tmp_path, monkeypatch):
    monkeypatch.setitem(engine_install.install.__kwdefaults__, "pauses", ())  # the installer's own tries: its tests
    made: list[Release] = []

    def make(*answers: Answer) -> Release:
        made.append(Release(tmp_path, monkeypatch, *answers))
        return made[-1]

    yield make
    for each in made:
        each.setup.close()
        each.server.close()
    until(lambda: not running())


def running() -> list[threading.Thread]:
    """The threads of a setup; the client's have names like these."""
    names = ("snappy-engine-install", "snappy-engine-repair")
    return [thread for thread in threading.enumerate() if thread.name in names]


def test_a_server_that_fails_and_comes_back(release) -> None:
    there = release(reply(b"<html>", 502), reply(b"<html>sign in", 200))
    assert not there.setup.ensure()
    until(lambda: there.engine.state == "ready" and not running())
    assert "The audio engine could not be downloaded: HTTP Error 502: Bad Gateway" in there.notes
    assert there.notes[0] == "Downloading audio engine… 0%" and there.notes[-1] == ""
    assert [path.name for path in there.binary.parents[1].iterdir()] == ["2-x"]


def test_a_folder_that_cannot_be_written_is_said_and_tried_again(release) -> None:
    """The user would read "Downloading audio engine… 0%" for ever."""
    there = release()
    there.binary.parents[1].write_text("a file is in its place")
    there.setup.ensure()
    until(lambda: there.setup.note.startswith("The audio engine could not be installed: "))
    there.binary.parents[1].unlink()
    until(lambda: there.engine.state == "ready" and not running())
    assert there.setup.note == "" and there.binary.is_file()


@pytest.mark.parametrize("asked", ["ensure", "repair"])
def test_closing_anki_waits_for_no_server(release, asked: str) -> None:
    """The server is silent; the time limit is half a minute."""
    there, ended = release(silent), threading.Event()

    def repair() -> None:
        with pytest.raises(StoppedError):
            there.setup.repair(lambda *_step: None)
        ended.set()

    if asked == "ensure":
        there.setup.ensure()
        ended.set()
    else:
        threading.Thread(target=repair).start()
    until(lambda: there.server.asked)
    notes = list(there.notes)
    there.setup.close()
    assert ended.wait(2)
    assert all(thread.daemon for thread in running())  # Python ends without them
    there.server.closed.set()  # the server ends the connection
    until(lambda: not running())
    assert there.notes == notes and not there.binary.exists()


def test_closing_anki_while_an_engine_starts(release) -> None:
    there, ended = release(), threading.Event()
    there.engine.after_start = "starting"

    def repair() -> None:
        with pytest.raises(StoppedError):
            there.setup.repair(lambda *_step: None)
        ended.set()

    threading.Thread(target=repair).start()
    until(lambda: there.engine.state == "starting")
    there.setup.close()
    assert ended.wait(2)
