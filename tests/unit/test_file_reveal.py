"""Folder: show the current file in the system file manager (F-TB-08), as the original's file_reveal.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from snappy_audio_editor.file_reveal import RevealError, reveal, reveal_command


def _which(found: dict[str, str]):
    return lambda name: found.get(name)


def test_macos_selects_the_file_in_finder(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp3"
    assert reveal_command(source, "Darwin", _which({})) == ("open", "-R", str(source))


def test_windows_selects_the_file_in_explorer(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp3"
    assert reveal_command(source, "Windows", _which({})) == ("explorer.exe", "/select,", str(source))


def test_linux_opens_the_parent_folder_with_xdg_open(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp3"
    assert reveal_command(source, "Linux", _which({"xdg-open": "/usr/bin/xdg-open"})) == (
        "/usr/bin/xdg-open",
        str(tmp_path),
    )


def test_without_xdg_open_linux_falls_back_to_qt(tmp_path: Path) -> None:
    assert reveal_command(tmp_path / "clip.mp3", "Linux", _which({})) is None


def test_reveal_launches_the_command_detached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"x")
    launched: list[tuple[str, ...]] = []
    monkeypatch.setattr("snappy_audio_editor.file_reveal.platform.system", lambda: "Darwin")
    monkeypatch.setattr("snappy_audio_editor.file_reveal.subprocess.Popen", lambda argv, **_: launched.append(argv))
    reveal(source)
    assert launched == [("open", "-R", str(source.resolve()))]


def test_a_launch_failure_is_a_reveal_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"x")

    def fail(argv: tuple[str, ...], **_: object) -> None:
        raise OSError("no such program")

    monkeypatch.setattr("snappy_audio_editor.file_reveal.platform.system", lambda: "Darwin")
    monkeypatch.setattr("snappy_audio_editor.file_reveal.subprocess.Popen", fail)
    with pytest.raises(RevealError):
        reveal(source)


def test_the_qt_fallback_failing_is_a_reveal_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"x")
    opened: list[str] = []
    monkeypatch.setattr("snappy_audio_editor.file_reveal.platform.system", lambda: "Linux")
    monkeypatch.setattr("snappy_audio_editor.file_reveal.shutil.which", lambda _name: None)
    monkeypatch.setattr("snappy_audio_editor.file_reveal._open_with_qt", lambda folder: opened.append(folder) or False)
    with pytest.raises(RevealError):
        reveal(source)
    assert opened == [str(tmp_path.resolve())]


def test_a_missing_file_is_not_revealed(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        reveal(tmp_path / "gone.mp3")
