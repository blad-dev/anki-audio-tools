"""When the engine is fetched, repaired or installed from a file (F-RUN-01, SPEC §7)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from snappy_audio_editor import engine_install, engine_setup
from snappy_audio_editor.engine_install import InstallError, StoppedError
from snappy_audio_editor.engine_setup import EngineSetup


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


def until(condition) -> None:
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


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
