"""engine_client: protocol, callbacks on the main thread, cancellation and crash restart (SPEC §5.1)."""

from __future__ import annotations

import itertools
import queue
import sys
import threading
import time
from pathlib import Path

import pytest
from snappy_audio_editor import engine_client
from snappy_audio_editor.engine_client import EngineClient, workers_for
from snappy_audio_editor.errors import AQE_RUNTIME_ENGINE_STOPPED

FAKE = [sys.executable, "-I", str(Path(__file__).with_name("fake_engine.py"))]


class MainThread:
    """Collects callbacks the way mw.taskman.run_on_main would, and runs them on the test thread."""

    def __init__(self) -> None:
        self.calls: queue.Queue = queue.Queue()

    def __call__(self, fn) -> None:
        self.calls.put(fn)

    def run_next(self, timeout: float = 10.0) -> None:
        self.calls.get(timeout=timeout)()

    def run_until(self, predicate, timeout: float = 10.0) -> None:
        while not predicate():
            self.run_next(timeout)


def wait_for(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


@pytest.fixture
def main_thread():
    return MainThread()


def client(main_thread, mode: str, *extra: str, **kwargs) -> EngineClient:
    engine = EngineClient([*FAKE, mode, *extra], run_on_main=main_thread, **kwargs)
    engine.start()
    return engine


def test_replies_arrive_through_run_on_main_in_request_order(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        replies = []
        for index in range(3):
            engine.request("probe", {"path": f"/{index}.mp3"}, callback=replies.append, key="1:0")
        for _ in range(3):
            main_thread.run_next()
        assert [reply["ok"]["params"]["path"] for reply in replies] == ["/0.mp3", "/1.mp3", "/2.mp3"]
        assert replies[0]["ok"]["key"] == "1:0"
        assert replies[0]["ok"]["lane"] == "interactive"
        assert engine.ready_info["engine"] == "fake"
    finally:
        engine.stop()


def test_a_large_reply_is_read_in_blocks_not_byte_by_byte(main_thread) -> None:
    # A 60 s clip's graph is ~50 KB; read a byte at a time it cost P5 60 ms. 4 MB that way takes 4 s and more.
    engine = client(main_thread, "echo")
    try:
        times = []
        for _ in range(3):
            replies = []
            engine.request("probe", {"path": "/a.mp3", "pad": "x" * 4_000_000}, callback=replies.append)
            started = time.perf_counter()
            main_thread.run_next()
            times.append(time.perf_counter() - started)
            assert len(replies[0]["ok"]["params"]["pad"]) == 4_000_000
        assert min(times) < 2  # the fastest: a machine that others use, too, stops now and then
    finally:
        engine.stop()


def test_callbacks_never_run_on_the_reader_thread(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        threads = []
        engine.request("probe", {}, callback=lambda _reply: threads.append(threading.current_thread()))
        main_thread.run_next()
        assert threads == [threading.main_thread()]
    finally:
        engine.stop()


def test_on_reply_runs_off_the_main_thread_and_its_result_reaches_the_callback(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        threads, replies = [], []

        def on_reply(reply):
            threads.append(threading.current_thread().name)
            return {**reply, "added": "clip.mp3"}

        engine.request("probe", {"path": "/a.mp3"}, callback=replies.append, on_reply=on_reply)
        main_thread.run_next()
        assert threads == ["snappy-engine-reader"]
        assert replies[0]["added"] == "clip.mp3" and "ok" in replies[0]
    finally:
        engine.stop()


def test_progress_reaches_on_progress_on_the_main_thread_before_the_reply(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        events = []
        engine.request(
            "progress",
            {"progress": {"ffmpeg_equivalent": ["ffmpeg", "-i", "a.mp3"]}},
            callback=lambda reply: events.append(("reply", threading.current_thread())),
            on_progress=lambda progress: events.append((progress, threading.current_thread())),
        )
        main_thread.run_until(lambda: len(events) == 2)
        assert events == [
            ({"ffmpeg_equivalent": ["ffmpeg", "-i", "a.mp3"]}, threading.main_thread()),
            ("reply", threading.main_thread()),
        ]
    finally:
        engine.stop()


def test_progress_without_on_progress_is_ignored(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        replies = []
        engine.request("progress", {"progress": {"fraction": 0.5}}, callback=replies.append)
        main_thread.run_next()
        assert "ok" in replies[0]
    finally:
        engine.stop()


def test_on_reply_failing_becomes_an_error_reply(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        replies = []

        def on_reply(_reply):
            raise OSError("disk full")

        engine.request("probe", {"path": "/a.mp3"}, callback=replies.append, on_reply=on_reply)
        main_thread.run_next()
        assert replies[0]["error"]["code"] == "AQE-AUDIO-001"
        assert "disk full" in replies[0]["error"]["message"]
    finally:
        engine.stop()


def test_requests_sent_before_ready_are_delivered(main_thread) -> None:
    engine = EngineClient([*FAKE, "echo"], run_on_main=main_thread)
    replies = []
    engine.request("probe", {"path": "early"}, callback=replies.append, lane="background")
    engine.start()
    try:
        main_thread.run_next()
        assert replies[0]["ok"]["params"] == {"path": "early"}
        assert replies[0]["ok"]["lane"] == "background"
    finally:
        engine.stop()


@pytest.mark.parametrize(
    ("chosen", "cores", "workers"),
    [
        (0, 16, 4),
        (0, 6, 3),
        (0, 1, 1),
        (1, 16, 1),
        (8, 16, 8),
        (8, 4, 4),
        (2, 1, 1),
        (3, 16, 4),
        ("8", 16, 4),
        (None, 2, 1),
    ],
)
def test_the_files_at_once_are_the_users_choice_or_half_the_cores(chosen: object, cores: int, workers: int) -> None:
    assert workers_for({"batch_files_at_once": chosen}, cores) == workers


def test_a_new_number_of_workers_reaches_the_engine_that_runs_and_the_next_one(main_thread) -> None:
    client = EngineClient([*FAKE, "echo"], run_on_main=main_thread, background_workers=4)
    client.set_background_workers(4)  # nothing new, and none runs yet
    client.set_background_workers(2)
    client.start()
    try:
        first = client.call("probe", {})["ok"]
        client.set_background_workers(8)
        client.set_background_workers(8)
        second = client.call("probe", {})["ok"]
        client.halt()
        client.start()
        third = client.call("probe", {})["ok"]
    finally:
        client.stop()
    assert (first["workers"], first["controls"]) == ("2", [])
    assert (second["workers"], second["controls"]) == ("2", [{"control": "workers", "count": 8}])
    assert (third["workers"], third["controls"]) == ("8", [])


def test_cancel_sends_the_control_and_drops_the_reply(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        replies = []
        request_id = engine.request("sleep", {"ms": 100}, callback=replies.append)
        engine.cancel(request_id)
        engine.request("probe", {"path": "after"}, callback=replies.append)
        main_thread.run_next()
        time.sleep(0.2)
        assert main_thread.calls.empty()
        assert [reply["ok"]["params"] for reply in replies] == [{"path": "after"}]
    finally:
        engine.stop()


def test_a_file_that_was_made_all_the_same_goes_with_the_cancelled_job(main_thread, tmp_path) -> None:
    """The cancel and the reply passed each other. It stayed in the temporary folder until Anki closed."""
    engine = client(main_thread, "echo")
    try:
        heard = []
        for name, on_reply in (("edit", lambda reply: heard.append(reply) or reply), ("batch", None)):
            made = tmp_path / f"{name}.mp3"
            engine.cancel(engine.request("render", {"made": str(made)}, callback=heard.append, on_reply=on_reply))
        engine.request("probe", {}, callback=lambda _: None)
        main_thread.run_next()
        assert list(tmp_path.iterdir()) == []
        assert [reply["ok"]["output"] for reply in heard] == [str(tmp_path / "edit.mp3")]  # a preset ends its steps
    finally:
        engine.stop()


def test_a_crash_fails_requests_in_flight_with_a_code_and_restarts(main_thread, tmp_path) -> None:
    log = tmp_path / "starts.log"
    engine = client(main_thread, "log", str(log), "crash", backoff=(0.05, 0.1), max_restarts=5)
    try:
        replies = []
        engine.request("probe", {}, callback=replies.append)
        main_thread.run_next()
        assert replies[0]["error"]["code"] == "AQE-RUNTIME-004"
        wait_for(lambda: log.exists() and len(log.read_text().splitlines()) >= 2)
        wait_for(lambda: engine.state == "ready")
    finally:
        engine.stop()


def test_a_crash_leaves_no_half_made_file(main_thread, tmp_path) -> None:
    """Nobody gets to know of it: it stayed in the temporary folder until Anki closed."""
    for name in ("one [1].mp3", "one [1]_noisy.wav", "two.mp3", "another.mp3"):
        (tmp_path / name).write_bytes(b"half")
    engine = client(main_thread, "crash", backoff=(0.01,))
    try:
        replies = []
        job = {"source": "a.mp3", "output_dir": str(tmp_path)}
        engine.cancel(engine.request("render", {**job, "output_stem": "two"}, callback=replies.append))
        engine.request("render", {**job, "output_stem": "one [1]"}, callback=replies.append)
        main_thread.run_until(lambda: len(replies) == 1)
        assert [path.name for path in tmp_path.iterdir()] == ["another.mp3"]
    finally:
        engine.stop()


def test_restarts_back_off_and_give_up_after_five_in_a_minute(main_thread, tmp_path) -> None:
    log = tmp_path / "starts.log"
    states = []
    engine = client(
        main_thread,
        "log",
        str(log),
        "crash-now",
        backoff=(0.02, 0.04, 0.08, 0.16),
        max_restarts=5,
        on_state=states.append,
    )
    try:
        wait_for(lambda: engine.state == "failed", timeout=10)
        starts = [float(value) for value in log.read_text().splitlines()]
        assert len(starts) == 6  # the first start and five restarts
        gaps = [later - earlier for earlier, later in itertools.pairwise(starts)]
        assert gaps[0] >= 0.02 and gaps[1] >= 0.04 and gaps[2] >= 0.08 and gaps[3] >= 0.16 and gaps[4] >= 0.16
        replies = []
        engine.request("probe", {}, callback=replies.append)
        main_thread.run_until(lambda: replies)
        assert replies[0]["error"]["code"] == "AQE-RUNTIME-005"
        assert "failed" in states
        engine._gave_up -= 60  # what the user does a minute later tries again: only another profile did before
        engine.request("probe", {}, callback=replies.append)
        assert engine.state != "failed"
        wait_for(lambda: engine.state == "failed", timeout=10)
        assert len(log.read_text().splitlines()) == 12
    finally:
        engine.stop()


def test_an_engine_that_hangs_is_replaced(main_thread) -> None:
    subject = client(main_thread, "echo", hang_seconds=0.4, backoff=(0.05,))
    try:
        replies = []
        subject.request("sleep", {"ms": 60_000}, callback=replies.append)
        main_thread.run_until(lambda: replies)
        assert replies[0]["error"]["code"] == "AQE-RUNTIME-004"
        wait_for(lambda: subject.state == "ready")
        assert subject.call("probe", {"a": 1})["ok"]["params"] == {"a": 1}
        replaced = subject.process
        time.sleep(0.8)  # nothing asked: that is no hang
        assert subject.process is replaced and subject.state == "ready"
    finally:
        subject.stop()


def test_a_protocol_mismatch_is_not_restarted(main_thread) -> None:
    engine = client(main_thread, "protocol2")
    try:
        wait_for(lambda: engine.state == "mismatch")
        replies = []
        engine.request("probe", {}, callback=replies.append)
        main_thread.run_until(lambda: replies)
        assert replies[0]["error"]["code"] == "AQE-RUNTIME-006"
    finally:
        engine.stop()


def test_a_missing_binary_fails_requests_with_runtime_003(main_thread, tmp_path) -> None:
    engine = EngineClient([str(tmp_path / "no-engine")], run_on_main=main_thread, backoff=(0.01,), max_restarts=1)
    engine.start()
    try:
        replies = []
        engine.request("probe", {}, callback=replies.append)
        main_thread.run_next()
        assert replies[0]["error"]["code"] == "AQE-RUNTIME-003"
    finally:
        engine.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no executable bit")
def test_an_engine_that_may_not_run_says_how_to_allow_it(main_thread, tmp_path) -> None:
    program = tmp_path / "the engine"
    program.write_bytes(b"")
    engine = EngineClient([str(program)], run_on_main=main_thread)
    engine.start()
    try:
        replies = []
        engine.request("probe", {}, callback=replies.append)
        main_thread.run_until(lambda: replies)
        assert f"chmod +x '{program}'" in replies[0]["error"]["message"]
        assert engine_client._why_blocked(FileNotFoundError(2, "gone"), "engine") == ""
        monkey = OSError(22, "a virus")
        monkey.winerror = 225  # type: ignore[attr-defined]
        assert engine_client._why_blocked(monkey, "engine") != ""
    finally:
        engine.stop()


def test_stop_ends_the_engine_and_the_reader_thread(main_thread) -> None:
    engine = client(main_thread, "echo")
    wait_for(lambda: engine.state == "ready")
    process = engine.process
    engine.stop()
    assert process is not None and process.wait(timeout=5) is not None
    assert engine.state == "stopped"
    wait_for(lambda: not engine.reader_alive())


def test_call_waits_for_the_reply_and_returns_failures_and_a_stop_too(main_thread, tmp_path) -> None:
    engine = client(main_thread, "echo")
    assert engine.call("probe", {"path": "/a.mp3"})["ok"]
    answers: list = []
    silent = client(main_thread, "silent")
    waiting = threading.Thread(target=lambda: answers.append(silent.call("probe", {})))
    waiting.start()
    silent.stop()
    waiting.join(5)
    assert answers[0]["error"]["code"] == "AQE-RUNTIME-004"
    engine.stop()
    missing = EngineClient([str(tmp_path / "none")], run_on_main=lambda fn: fn())
    missing.start()
    assert missing.call("probe", {})["error"]["code"] == "AQE-RUNTIME-003"
    missing.stop()


def test_a_failed_job_is_reported_with_what_it_tried(main_thread) -> None:
    failed: list[tuple] = []
    engine = client(main_thread, "fail", on_failure=lambda *args: failed.append(args))
    try:
        replies = []
        for method in ("render", "cancelled", "unchanged"):
            engine.request(method, {"source": "a.mp3"}, callback=replies.append)
        main_thread.run_until(lambda: len(replies) == 3)
        assert failed == [("render", {"source": "a.mp3"}, {"code": "X", "message": "render"}, [["ffmpeg", "-y"]])]
    finally:
        engine.stop()


def test_the_jobs_of_a_crashed_engine_are_reported(main_thread) -> None:
    failed: list[tuple] = []
    engine = client(main_thread, "crash", on_failure=lambda *args: failed.append(args), backoff=(0.01,))
    try:
        replies = []
        engine.request("render", {"source": "a.mp3"}, callback=replies.append)
        main_thread.run_until(lambda: len(replies) == 1)
        assert [(method, error["code"]) for method, _params, error, _commands in failed] == [
            ("render", AQE_RUNTIME_ENGINE_STOPPED)
        ]
    finally:
        engine.stop()


def test_what_the_engine_logs_is_logged(main_thread, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="snappy_audio_editor")
    engine = client(main_thread, "crash", backoff=(5.0,))
    try:
        engine.request("render", {}, callback=lambda _reply: None)
        wait_for(lambda: "boom" in caplog.text and "exit code 3" in caplog.text)
    finally:
        engine.stop()


def test_a_waiting_call_hears_of_the_progress(main_thread) -> None:
    engine = client(main_thread, "echo")
    try:
        heard: list[dict] = []
        reply = engine.call("progress", {"progress": {"check": "MP3"}}, on_progress=heard.append)
        assert "ok" in reply
        main_thread.run_until(lambda: heard == [{"check": "MP3"}])
    finally:
        engine.stop()


def test_the_engine_opens_no_console_window_on_windows(main_thread, monkeypatch) -> None:
    asked: list[dict] = []

    def popen(*_args, **options):
        asked.append(options)
        raise OSError

    monkeypatch.setattr(engine_client.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(engine_client.subprocess, "Popen", popen)
    subject = client(main_thread, "normal")
    subject.start()
    wait_for(lambda: asked)
    subject.stop()
    assert {options["creationflags"] for options in asked} == {0x08000000}  # it may have tried again by now
