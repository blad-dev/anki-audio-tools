from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

import pytest
from snappy_audio_editor import pause_artifacts
from snappy_audio_editor.pause_artifacts import clean_up, new_run

NOW = datetime(2026, 12, 22, 20, 1, 2, 345678)
DAY = 86_400


def test_a_run_folder_is_named_after_its_clip_the_moment_and_a_token(tmp_path: Path) -> None:
    run = new_run(tmp_path, "Größe – 1 (a).mp3", now=NOW, token="0a1b2c3d")
    assert run == tmp_path / "Gr_e_1_a__20261222_200102_345678_0a1b2c3d"
    assert new_run(tmp_path, "音声.mp3", now=NOW, token="0a1b2c3d").name == "audio__20261222_200102_345678_0a1b2c3d"
    assert re.fullmatch(r"clip__\d{8}_\d{6}_\d{6}_[0-9a-f]{8}", new_run(tmp_path, "clip.mp3").name)
    assert not run.exists()  # the engine makes it


def test_a_long_name_is_cut_to_what_the_file_system_takes(tmp_path: Path) -> None:
    run = new_run(tmp_path, "x" * 300 + ".mp3", now=NOW, token="0a1b2c3d", windows=False)
    assert len(run.name) == 255
    assert run.name.endswith("x__20261222_200102_345678_0a1b2c3d")


def test_on_windows_the_longest_file_in_the_folder_stays_within_259_characters() -> None:
    root = Path("C:/Users/someone/AppData/Roaming/Anki2/addons21/snappy_audio_editor/aqe_artifacts")
    run = new_run(root, "x" * 300 + ".mp3", now=NOW, token="0a1b2c3d", windows=True)
    assert len(f"{root}/{run.name}/04_detected_pause_intervals.json") == 259
    with pytest.raises(ValueError, match="too long for Windows"):
        new_run(Path("C:/" + "y" * 200), "clip.mp3", windows=True)


def _folder(root: Path, name: str, age_days: float) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}")
    changed = NOW.timestamp() - age_days * DAY
    os.utime(folder, (changed, changed))
    return folder


def test_run_folders_older_than_30_days_go_and_nothing_else(tmp_path: Path) -> None:
    root = tmp_path / "aqe_artifacts"
    old = _folder(root, "clip__20261101_200102_345678_0a1b2c3d", 31)
    recent = _folder(root, "clip__20261125_200102_345678_0a1b2c3d", 29)
    foreign = _folder(root, "my notes", 400)
    outside = _folder(tmp_path, "elsewhere", 400)
    link = root / "clip__20261101_200102_345678_ffffffff"
    link.symlink_to(outside, target_is_directory=True)
    older = _folder(root, "clip__20261001_200102_345678_0a1b2c3d", 62)
    assert clean_up(root, now=NOW.timestamp()) == 2
    assert not old.exists() and not older.exists()
    assert recent.exists() and foreign.exists() and link.is_symlink() and (outside / "manifest.json").exists()


def test_cleaning_runs_at_most_once_a_day(tmp_path: Path) -> None:
    root = tmp_path / "aqe_artifacts"
    now = NOW.timestamp()
    assert clean_up(root, now=now) == 0
    assert not root.exists()  # nothing kept yet: nothing to write down either
    root.mkdir()
    assert clean_up(root, now=now) == 0
    late = _folder(root, "clip__20261101_200102_345678_0a1b2c3d", 31)
    assert clean_up(root, now=now) == 0
    assert clean_up(root, now=now + DAY - 60) == 0
    assert late.exists()
    assert clean_up(root, now=now + DAY) == 1
    assert not late.exists()
    ahead = _folder(root, "clip__20261101_200102_345678_1a1b2c3d", 31)
    assert clean_up(root, now=now - 5 * DAY) == 0  # the clock went back: cleaned "in the future", so again from here
    assert clean_up(root, now=now - 4 * DAY + 60) == 0
    assert ahead.exists()


def test_the_session_starts_the_clean_up_thread_once_an_hour(monkeypatch, tmp_path: Path) -> None:
    started: list[tuple[str, dict[str, object]]] = []
    now = [100.0]

    class Thread:
        def __init__(self, *, name: str, **work: object) -> None:
            self.name, self.work = name, work

        def start(self) -> None:
            started.append((self.name, self.work))

    monkeypatch.setattr(pause_artifacts, "_asked", None)
    monkeypatch.setattr(pause_artifacts.threading, "Thread", Thread)
    monkeypatch.setattr(pause_artifacts.time, "monotonic", lambda: now[0])
    pause_artifacts.start_clean_up(tmp_path)
    now[0] += 3599
    pause_artifacts.start_clean_up(tmp_path)
    # A daemon: Anki does not wait for it when it closes.
    assert started == [("snappy-clean-up", {"target": clean_up, "args": (tmp_path,), "daemon": True})]
    now[0] += 1
    pause_artifacts.start_clean_up(tmp_path)
    assert len(started) == 2


def test_on_windows_a_folder_always_keeps_a_part_of_the_clips_name() -> None:
    names = []
    with pytest.raises(ValueError, match="too long for Windows"):
        for length in range(100, 260):
            names.append(new_run(Path("C:/" + "y" * length), "clip.mp3", now=NOW, token="0a1b2c3d", windows=True).name)
    assert names[0].startswith("clip__") and names[-1].startswith("c__")


def test_the_clean_up_goes_by_the_clock_and_passes_over_what_it_cannot_delete(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "aqe_artifacts"
    old = _folder(root, "clip__20201101_200102_345678_0a1b2c3d", 31)
    os.utime(old, (0, 0))
    remove = os.rmdir

    def locked(path: str, **options: int) -> None:
        raise PermissionError("another program has it open")

    monkeypatch.setattr(pause_artifacts.os, "rmdir", locked)
    assert clean_up(root) == 0 and old.exists()
    monkeypatch.setattr(pause_artifacts.os, "rmdir", remove)
    (root / ".cleaned").unlink()
    os.utime(old, (0, 0))
    assert clean_up(root) == 1 and not old.exists()
