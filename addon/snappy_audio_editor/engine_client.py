"""The engine process: start, protocol 1, futures, cancel and crash restart (SPEC §5.1).

Pure Python, no Anki imports. One reader thread owns the process: it starts it, reads
every reply, and restarts it after a crash with backoff. Replies reach the caller through
``run_on_main`` (``mw.taskman.run_on_main`` in Anki), so callbacks never run on the reader.
"""

from __future__ import annotations

import glob
import io
import json
import logging
import os
import shlex
import subprocess  # nosec B404
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, NamedTuple, cast

from .contracts import ENGINE_PROTOCOL
from .errors import (
    AQE_AUDIO_PROCESSING_FAILED,
    AQE_RUNTIME_ASSET_MISSING,
    AQE_RUNTIME_ENGINE_FAILED,
    AQE_RUNTIME_ENGINE_MISMATCH,
    AQE_RUNTIME_ENGINE_STOPPED,
)
from .l10n import tr

if TYPE_CHECKING:
    from .contracts import Lane

Reply = dict[str, Any]
Callback = Callable[[Reply], None]
OnReply = Callable[[Reply], Reply]
OnProgress = Callable[[dict[str, Any]], None]
# Gets the method, its params, the error and the commands that do by hand what was tried.
OnFailure = Callable[[str, dict[str, Any], dict[str, Any], list[list[str]]], None]

DEFAULT_BACKOFF = (0.5, 1.0, 2.0, 4.0)
CANCELLED = "AQE-ENGINE-CANCELLED"
logger = logging.getLogger(__name__)


def _error(code: str, message: str) -> Reply:
    return {"error": {"code": code, "message": message}}


class _Request(NamedTuple):
    method: str
    params: dict[str, Any]
    callback: Callback
    on_reply: OnReply | None
    on_progress: OnProgress | None
    commands: list[list[str]]


def _why_blocked(error: OSError, program: str) -> str:
    """What to do when the system does not let the engine run (F-OPS-23); "" when it is not there."""
    # Windows: access denied, a virus or unwanted software found, blocked by a group policy.
    if not isinstance(error, PermissionError) and getattr(error, "winerror", None) not in (5, 225, 226, 1260):
        return ""
    if sys.platform == "win32":
        return tr(
            "Windows Security, an antivirus program or your organization blocked the audio engine. Close Anki, open Windows Security > Virus & threat protection > Protection history, allow this file and start Anki again: {0}",  # noqa: E501
            program,
        )
    return tr(
        "The system does not allow the audio engine to run. Close Anki, run this command in a terminal and start Anki again: {0}",  # noqa: E501
        f"chmod +x {shlex.quote(program)}",
    )


FILES_AT_ONCE = "batch_files_at_once"


def files_at_once(value: object) -> int | None:
    """``value`` as that setting, where 0 leaves the number to the add-on; None when it is none of its numbers."""
    return value if type(value) is int and value in (0, 1, 2, 4, 8) else None


def workers_for(config: dict[str, Any], cores: int) -> int:
    """How many files to work on at once: what the user chose, but no more than the cores; else half of them, at most 4
    (owner, 2026-12-22, after measuring 1, 4 and 8)."""
    chosen = files_at_once(config.get(FILES_AT_ONCE))
    return max(1, min(chosen, cores) if chosen else min(4, cores // 2))


class EngineClient:
    """Talks to one snappy-engine process. All public methods are thread-safe."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        run_on_main: Callable[[Callable[[], None]], None],
        on_state: Callable[[str], None] | None = None,
        on_failure: OnFailure | None = None,
        backoff: Sequence[float] = DEFAULT_BACKOFF,
        max_restarts: int = 5,
        restart_window: float = 60.0,
        background_workers: int = 1,
        hang_seconds: float = 20 * 60,  # what the original gave its slowest tools
    ) -> None:
        self._command = list(command)
        self._env = {**os.environ, "SNAPPY_BACKGROUND_WORKERS": str(background_workers)}
        self._run_on_main = run_on_main
        self._on_state = on_state
        self._on_failure = on_failure
        self._backoff = tuple(backoff)
        self._max_restarts = max_restarts
        self._restart_window = restart_window
        self._lock = threading.Lock()
        self._pending: dict[int, _Request] = {}
        self._canceled: dict[int, _Request] = {}  # renders: the file may be there already when the cancel arrives
        self._unsent: list[str] = []
        self._next_id = 1
        self._stopping = threading.Event()
        self._halting = False
        self._hang_seconds = hang_seconds
        self._heard = 0.0  # when the engine last said something, or was first asked
        self._thread: threading.Thread | None = None
        self._restarts: deque[float] = deque()
        self._gave_up = 0.0
        self.process: subprocess.Popen[bytes] | None = None
        self.state = "idle"
        self._missing = ""  # why the installed engine may not start
        self.ready_info: dict[str, Any] = {}
        self.started_at: float | None = None
        self.ready_at: float | None = None

    # Public API -----------------------------------------------------------------------

    def start(self) -> None:
        """Start the engine in the background; returns at once. Also after it was missing, halted or gave up."""
        with self._lock:
            self._begin_locked()

    def _begin_locked(self) -> None:
        if self._thread is not None:
            return
        self._halting = False
        self._restarts.clear()
        self._set_state("starting")
        self._thread = threading.Thread(target=self._run, name="snappy-engine-reader", daemon=True)
        self._thread.start()

    def request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        callback: Callback,
        lane: Lane = "interactive",
        key: str | None = None,
        on_reply: OnReply | None = None,
        on_progress: OnProgress | None = None,
    ) -> int:
        """Queue a request; ``callback(reply)`` runs on the main thread with ``ok`` or ``error``.

        ``on_reply(reply)``, if given, runs first on the reader thread, for slow work such as
        disk I/O that must stay off the main thread; what it returns goes to the callback.
        ``on_progress(progress)``, if given, runs on the main thread for each progress message.
        """
        with self._lock:
            request_id = self._next_id
            self._next_id += 1
            if self.state == "failed" and time.monotonic() - self._gave_up > self._restart_window:
                self._begin_locked()
            failure = self._failure_for_state()
            if failure is not None:
                self._deliver(callback, failure)
                return request_id
            message: dict[str, Any] = {"id": request_id, "method": method, "params": params, "lane": lane}
            if key is not None:
                message["key"] = key
            logger.debug("request %s: %s", request_id, method)
            if not self._pending:
                self._heard = time.monotonic()
            self._pending[request_id] = _Request(method, params, callback, on_reply, on_progress, [])
            self._send_locked(json.dumps(message))
            return request_id

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        lane: Lane = "background",
        canceled: Callable[[], bool] = lambda: False,
        on_progress: OnProgress | None = None,
    ) -> Reply:
        """Send a request and wait for its reply; for worker threads only, as the main thread delivers failures.
        Once ``canceled`` says so, the engine stops the job and the reply is an error."""
        arrived = threading.Event()
        replies: list[Reply] = []

        def take(reply: Reply) -> Reply:
            replies.append(reply)
            arrived.set()
            return reply

        def failed(reply: Reply) -> None:
            if not replies:
                take(reply)

        request_id = self.request(method, params, callback=failed, lane=lane, on_reply=take, on_progress=on_progress)
        while not arrived.wait(0.2):
            if self._stopping.is_set():  # Anki is closing: no reply will come, and no main thread to say so
                return _error(AQE_RUNTIME_ENGINE_STOPPED, tr("The audio engine is stopped."))
            if canceled():
                self.cancel(request_id)
                return _error(CANCELLED, "cancelled")
        return replies[0]

    def cancel(self, request_id: int) -> None:
        """Cancel a request; its reply, if any, is dropped, with the file that a render made all the same."""
        with self._lock:
            pending = self._pending.pop(request_id, None)
            if pending is not None:
                if pending.method == "render":
                    self._canceled[request_id] = pending
                self._send_locked(json.dumps({"control": "cancel", "id": request_id}))

    def release_models(self) -> None:
        """Free the engine's models; the next use loads them again."""
        with self._lock:
            if self.state == "ready":
                self._send_locked(json.dumps({"control": "release"}))

    def set_background_workers(self, count: int) -> None:
        """How many background jobs run at once from now on, also after the engine is started again."""
        with self._lock:
            if self._env["SNAPPY_BACKGROUND_WORKERS"] == str(count):
                return
            self._env = {**self._env, "SNAPPY_BACKGROUND_WORKERS": str(count)}
            if self.state in ("starting", "ready"):  # one that is starting may have the old number
                self._send_locked(json.dumps({"control": "workers", "count": count}))

    def stop(self) -> None:
        """Stop the engine and the reader thread; pending requests are dropped."""
        self._stopping.set()
        with self._lock:
            self._pending.clear()
            self._canceled.clear()
            self._unsent.clear()
            process = self.process
            self._set_state("stopped")
        if process is not None and process.poll() is None:
            try:
                assert process.stdin is not None
                process.stdin.close()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired, AssertionError):
                process.kill()

    def halt(self) -> None:
        """Stop the engine until ``start``, so that its files can be replaced; waits for its end."""
        with self._lock:
            thread, process = self._thread, self.process
            self._halting = True
        if process is not None:
            process.kill()
        if thread is not None:
            thread.join(10)

    def reader_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # Internals ------------------------------------------------------------------------

    def _failure_for_state(self) -> Reply | None:
        if self.state == "failed":
            return _error(AQE_RUNTIME_ENGINE_FAILED, tr("The audio engine stopped repeatedly. Try again in a minute."))
        if self.state == "mismatch":
            return _error(AQE_RUNTIME_ENGINE_MISMATCH, tr("The audio engine does not match this add-on version."))
        if self.state == "missing":
            return _error(AQE_RUNTIME_ASSET_MISSING, self._missing or tr("The audio engine is not installed."))
        if self.state == "stopped":
            return _error(AQE_RUNTIME_ENGINE_STOPPED, tr("The audio engine is stopped."))
        return None

    def _set_state(self, state: str) -> None:
        self.state = state
        if self._on_state is not None:
            callback = self._on_state
            self._run_on_main(lambda: callback(state))

    def _deliver(self, callback: Callback, reply: Reply) -> None:
        self._run_on_main(lambda: callback(reply))

    def _send_locked(self, line: str) -> None:
        if self.state != "ready" or self.process is None or self.process.stdin is None:
            self._unsent.append(line)
            return
        try:
            self.process.stdin.write(line.encode("utf-8") + b"\n")
            self.process.stdin.flush()
        except OSError:
            pass  # the reader sees the crash and fails the request

    def _fail_pending_locked(self, reply: Reply) -> None:
        pending, self._pending = self._pending, {}
        self._canceled.clear()
        self._unsent.clear()
        for request in pending.values():
            self._report(request, reply)
            self._deliver(request.callback, reply)

    @staticmethod
    def _throw_away(request: _Request, reply: Reply) -> None:
        """The reply to a cancelled render: what waited for it ends its work, and nobody wants the file."""
        from .jobs import discard

        if request.on_reply is not None:
            with suppress(Exception):
                request.on_reply(reply)
        if made := (reply.get("ok") or {}).get("output"):
            discard(Path(made))

    @staticmethod
    def _drop_unfinished(*requests: _Request) -> None:
        """What an engine that has ended was making: nobody gets to know of these files."""
        from .jobs import discard

        for params in (request.params for request in requests):
            if "output_dir" in params and "output_stem" in params:
                for made in Path(params["output_dir"]).glob(f"{glob.escape(params['output_stem'])}*"):
                    discard(made)

    def _report(self, request: _Request, reply: Reply) -> None:
        """Tell of a job that failed; one that was cancelled or had nothing to do did not."""
        error = reply.get("error")
        if error is None or self._on_failure is None or error.get("code") == CANCELLED:
            return
        if not (error.get("detail") or {}).get("unchanged"):
            self._on_failure(request.method, request.params, error, request.commands)

    def _watch(self, process: subprocess.Popen[bytes]) -> None:
        """Ends an engine that owes a reply and says nothing; the reader then sees it as crashed."""
        while not self._stopping.wait(self._hang_seconds / 4):
            with self._lock:
                if self.process is not process:
                    return
                hangs = bool(self._pending) and time.monotonic() - self._heard > self._hang_seconds
            if hangs:
                logger.warning("the engine said nothing for %s s", self._hang_seconds)
                process.kill()
                return

    def _log_stderr(self, stream: IO[bytes]) -> None:
        with stream:
            for line in stream:
                logger.info("engine: %s", line.decode("utf-8", "replace").rstrip())

    def _run(self) -> None:
        while not self._stopping.is_set():
            outcome = self._run_once()
            if self._stopping.is_set():
                return
            with self._lock:
                if self._halting or outcome != "exited":  # nothing to restart
                    self._set_state("missing" if self._halting else outcome)
                    self._fail_pending_locked(cast("Reply", self._failure_for_state()))
                    self._thread = None
                    return
            now = time.monotonic()
            while self._restarts and now - self._restarts[0] > self._restart_window:
                self._restarts.popleft()
            with self._lock:
                if len(self._restarts) >= self._max_restarts:
                    self._gave_up = now
                    self._set_state("failed")
                    self._fail_pending_locked(
                        _error(
                            AQE_RUNTIME_ENGINE_FAILED, tr("The audio engine stopped repeatedly. Try again in a minute.")
                        )
                    )
                    self._thread = None
                    return
                self._set_state("restarting")
            delay = self._backoff[min(len(self._restarts), len(self._backoff) - 1)]
            self._restarts.append(now)
            if self._stopping.wait(delay):
                return
            with self._lock:
                if self._halting:
                    self._set_state("missing")
                    self._thread = None
                    return
                self._set_state("starting")

    def _run_once(self) -> str:
        """Run one engine process until it exits. Returns why it ended."""
        self.started_at = time.perf_counter()
        try:
            process = subprocess.Popen(  # nosec B603
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=self._env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # Windows would open a console for it
            )
        except OSError as error:
            logger.warning("the engine did not start: %s", error)
            self._missing = _why_blocked(error, self._command[0])
            return "missing"
        if sys.platform == "win32":
            from .windows_job import end_with_this_process

            end_with_this_process(process)
        with self._lock:
            self.process = process
        assert process.stdout is not None and process.stderr is not None
        threading.Thread(target=self._log_stderr, args=(process.stderr,), name="snappy-engine-log", daemon=True).start()
        threading.Thread(target=self._watch, args=(process,), name="snappy-engine-watch", daemon=True).start()
        # bufsize=0 keeps stdin unbuffered; read stdout through a buffer, as an unbuffered pipe reads a line
        # a byte at a time (a 60 s clip's ~50 KB graph took 60 ms that way, P5).
        for raw in io.BufferedReader(cast("io.RawIOBase", process.stdout), 1 << 16):
            self._heard = time.monotonic()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if message.get("event") == "ready":
                if not self._on_ready(message):
                    process.kill()
                    return "mismatch"
                continue
            request_id = message.get("id")
            if "progress" in message:
                with self._lock:
                    pending = self._pending.get(request_id)
                if pending is not None:
                    if "ffmpeg_equivalent" in message["progress"]:
                        pending.commands.append(message["progress"]["ffmpeg_equivalent"])
                    if pending.on_progress is not None:
                        self._deliver(pending.on_progress, message["progress"])
                continue
            with self._lock:
                pending = self._pending.pop(request_id, None)
                canceled = self._canceled.pop(request_id, None)
            if canceled is not None:
                self._throw_away(canceled, message)
            if pending is not None:
                logger.debug("request %s: %s", request_id, (message.get("error") or {}).get("code", "done"))
                self._report(pending, message)
                if pending.on_reply is not None:
                    try:
                        message = pending.on_reply(message)
                    except Exception as error:  # reported to the user as a failed edit
                        message = _error(AQE_AUDIO_PROCESSING_FAILED, f"Audio processing failed: {error}")
                self._deliver(pending.callback, message)
        exit_code = process.wait()
        with self._lock:
            self.process = None
            if not self._stopping.is_set():
                logger.warning("the engine stopped with exit code %s", exit_code)
                self._drop_unfinished(*self._pending.values(), *self._canceled.values())
                self._fail_pending_locked(
                    _error(AQE_RUNTIME_ENGINE_STOPPED, tr("The audio engine stopped unexpectedly."))
                )
        return "exited"

    def _on_ready(self, message: dict[str, Any]) -> bool:
        with self._lock:
            self.ready_at = time.perf_counter()
            self.ready_info = message
            if message.get("protocol") != ENGINE_PROTOCOL:
                self._set_state("mismatch")
                self._fail_pending_locked(
                    _error(AQE_RUNTIME_ENGINE_MISMATCH, tr("The audio engine does not match this add-on version."))
                )
                return False
            self._set_state("ready")
            unsent, self._unsent = self._unsent, []
            for line in unsent:
                self._send_locked(line)
            return True
