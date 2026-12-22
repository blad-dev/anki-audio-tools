"""Logs, events, crash data and the support report (F-RUN-02, F-RUN-03); pure."""

from __future__ import annotations

import json
import logging
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from snappy_audio_editor.diagnostics import DEBUG_EVENTS, EVENTS, Diagnostics
from snappy_audio_editor.support_report import LOG_TAIL_LINES, report_text, tail, write_report

NAME = "snappy_test_addon"
DENOISE = {
    "source": "/media/word.mp3",
    "steps": [{"op": "denoise", "algorithm": "rnnoise", "post_filter": False, "limit_db": 12}],
}
ERROR = {"code": "AQE-AUDIO-001", "message": "Invalid data found when processing input"}


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Diagnostics]]:
    monkeypatch.setattr(sys, "excepthook", lambda *_: None)
    monkeypatch.setattr(threading, "excepthook", lambda *_: None)
    all_made: list[Diagnostics] = []
    yield all_made
    for each in all_made:
        each.stop()


def start(made: list[Diagnostics], folder: Path, *, debug: bool = False) -> Diagnostics:
    diagnostics = Diagnostics(folder, NAME)
    made.append(diagnostics)
    diagnostics.start(debug=debug)
    return diagnostics


def events_file(folder: Path) -> list[dict[str, object]]:
    path = folder / "snappy_audio_editor_events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_the_log_gets_what_every_module_says(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path)
    logging.getLogger(f"{NAME}.editor").info("opened %s", "naïve.mp3")
    logging.getLogger(f"{NAME}.editor").debug("a detail")
    text = diagnostics.log_path.read_text(encoding="utf-8")
    assert "editor - INFO - opened naïve.mp3" in text
    assert "a detail" not in text


def test_debug_logging_adds_details_and_the_events_file(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path)
    log = logging.getLogger(f"{NAME}.editor")
    log.info("before")
    assert events_file(tmp_path) == []
    diagnostics.set_debug(True)
    log.debug("edit %s", 1)
    diagnostics.set_debug(False)
    log.debug("edit 2")
    log.info("after")
    assert [(event["level"], event["source"], event["event"]) for event in events_file(tmp_path)] == [
        ("DEBUG", "editor", "edit 1")
    ]
    assert events_file(tmp_path)[0]["session"] == diagnostics.session
    recent = [event["event"] for event in diagnostics.recent]
    assert recent[-3:] == ["before", "edit 1", "after"]


def test_only_the_last_events_are_kept_and_more_of_them_when_debugging(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path)
    log = logging.getLogger(NAME)
    for number in range(EVENTS + 5):
        log.info("%s", number)
    assert len(diagnostics.recent) == EVENTS
    assert diagnostics.recent[-1]["event"] == str(EVENTS + 4)
    diagnostics.set_debug(True)
    for number in range(EVENTS + 5):
        log.info("%s", number)
    assert len(diagnostics.recent) == 2 * EVENTS + 5 <= DEBUG_EVENTS


def test_the_logs_are_kept_within_their_sizes(made: list[Diagnostics], tmp_path: Path) -> None:
    start(made, tmp_path, debug=True)
    for _ in range(60):
        logging.getLogger(NAME).info("x" * 100_000)
    sizes = {path.name: path.stat().st_size for path in tmp_path.iterdir()}
    assert sorted(name for name in sizes if "events" not in name and ".log" in name) == [
        f"snappy_audio_editor.log{end}" for end in ("", ".1", ".2", ".3")
    ]
    assert sorted(name for name in sizes if "events" in name) == [
        f"snappy_audio_editor_events.jsonl{end}" for end in ("", ".1")
    ]
    assert max(sizes.values()) <= 1024 * 1024


def test_a_session_that_did_not_end_is_noticed_by_the_next(made: list[Diagnostics], tmp_path: Path) -> None:
    first = start(made, tmp_path)
    assert first.unfinished is None
    second = start(made, tmp_path)
    assert second.unfinished is not None
    assert second.unfinished["session"] == first.session
    second.finish()
    assert start(made, tmp_path).unfinished is None


def test_a_broken_session_file_is_no_problem(made: list[Diagnostics], tmp_path: Path) -> None:
    (tmp_path / "snappy_audio_editor_session.json").write_text("[1", encoding="utf-8")
    assert start(made, tmp_path).unfinished is None


def test_a_folder_that_cannot_be_written_does_not_stop_the_add_on(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path / "gone")
    logging.getLogger(NAME).info("still kept")
    assert diagnostics.recent[-1]["event"] == "still kept"


def test_the_files_can_be_deleted_and_are_made_again(made: list[Diagnostics], tmp_path: Path) -> None:
    """Anki replaces the add-on's folder on an update; Windows deletes no open file."""
    diagnostics = start(made, tmp_path, debug=True)
    logging.getLogger(NAME).info("old")
    diagnostics.release_files()
    for path in tmp_path.iterdir():
        path.unlink()
    logging.getLogger(NAME).info("new")
    assert "new" in diagnostics.log_path.read_text(encoding="utf-8")


def raised_in(folder: Path) -> BaseException:
    """An exception with a frame of a file in ``folder``."""
    try:
        exec(compile("raise ValueError('ours')", str(folder / "module.py"), "exec"), {})
    except ValueError as error:
        return error
    raise AssertionError


def test_uncaught_errors_of_ours_are_logged_and_everyones_go_on(
    made: list[Diagnostics], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    passed_on: list[object] = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, *_: passed_on.append(kind))
    monkeypatch.setattr(threading, "excepthook", lambda args: passed_on.append(args.exc_type))
    diagnostics = start(made, tmp_path)

    theirs = KeyError("another add-on")
    sys.excepthook(KeyError, theirs, None)
    assert diagnostics.latest_error is None

    ours = raised_in(tmp_path)
    sys.excepthook(ValueError, ours, ours.__traceback__)
    assert diagnostics.latest_error is not None
    assert "ValueError: ours" in str(diagnostics.latest_error["event"])

    def fail() -> None:
        raise raised_in(tmp_path)

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    assert passed_on == [KeyError, ValueError, ValueError]
    assert "ValueError: ours" in diagnostics.log_path.read_text(encoding="utf-8")


def test_failures_are_kept_by_what_failed(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path)
    voice = {**DENOISE, "steps": [{**DENOISE["steps"][0], "algorithm": "voice_only"}]}  # type: ignore[index, dict-item]
    diagnostics.job_failed("render", DENOISE, ERROR, [["ffmpeg", "-i", "a word.mp3"]])
    diagnostics.job_failed("render", voice, ERROR, [])
    diagnostics.job_failed("render", {"source": "a.mp3", "steps": [{"op": "shorten_pauses"}]}, ERROR, [])
    diagnostics.job_failed("analyze", {"path": "/media/b.mp3"}, ERROR, [])
    assert sorted(diagnostics.failures) == ["denoise", "other", "pauses", "voice_only"]
    assert diagnostics.failures["denoise"]["file"] == "/media/word.mp3"
    assert diagnostics.failures["denoise"]["commands"] == ["ffmpeg -i 'a word.mp3'"]
    assert diagnostics.failures["other"]["job"] == "analyze"
    assert "Invalid data" in diagnostics.log_path.read_text(encoding="utf-8")


def test_the_report_has_all_a_developer_needs(made: list[Diagnostics], tmp_path: Path) -> None:
    diagnostics = start(made, tmp_path)
    diagnostics.job_failed("render", DENOISE, ERROR, [["ffmpeg", "-y"], ["rnnoise"]])
    logging.getLogger(NAME).error("page error in settings: %s", "x is undefined")
    crash_log = tmp_path / "crash.log"
    crash_log.write_text("Fatal Python error: Segmentation fault\n", encoding="utf-8")
    text = report_text(
        diagnostics,
        about={"Add-on version": "1.0", "Release commit": ""},
        engine={"state": "ready", "checks": {"MP3": "ok"}},
        crash_log=crash_log,
    )
    assert text.startswith("Snappy Audio Editor Support Report\nGenerated: ")
    for part in (
        "Add-on version: 1.0",
        "Release commit: n/a",
        '"MP3": "ok"',
        "Latest denoise failure\n",
        "File: /media/word.mp3",
        "Message: AQE-AUDIO-001: Invalid data found when processing input",
        "1. ffmpeg -y\n2. rnnoise",
        "Latest Voice Only failure\nNone in this session.",
        "Latest pause-shortening failure\nNone in this session.",
        "Latest error\n",
        "x is undefined",
        "Previous session ended cleanly: yes",
        "Fatal Python error: Segmentation fault",
        "Recent events",
        f"Log (last {LOG_TAIL_LINES} lines)",
    ):
        assert part in text, part


def test_the_report_goes_into_a_file_of_its_own(tmp_path: Path) -> None:
    first, second = write_report(tmp_path, "one"), write_report(tmp_path, "zwei ü")
    assert first != second
    assert first.parent == tmp_path / "support_reports"
    assert first.name.startswith("support-report-") and first.suffix == ".txt"
    assert second.read_text(encoding="utf-8") == "zwei ü"


def test_the_end_of_a_file(tmp_path: Path) -> None:
    path = tmp_path / "a.log"
    assert tail(path, 2) == f"File not found: {path}"
    path.write_text("", encoding="utf-8")
    assert tail(path, 2) == "(empty)"
    path.write_bytes(b"1\n2\n\xff3\n")
    assert tail(path, 2) == "2\n\ufffd3"
