"""Logs, recent events, crash data and failed jobs, for the support report (F-RUN-02, F-RUN-03).

Pure Python, no Anki imports. Everything comes from the package's loggers: what a module logs is also an event.
A crash of the whole process is written down by Anki itself, in the crash.log of its folder.
"""

from __future__ import annotations

import json
import logging
import os
import shlex
import sys
import threading
import traceback
import uuid
from collections import deque
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

EVENTS = 100
DEBUG_EVENTS = 2000
MAX_BYTES = 1024 * 1024
FILE = "snappy_audio_editor"
LINE = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

Event = dict[str, Any]


class Diagnostics:
    """One session of Anki. ``package`` is the name of the package, which its loggers start with."""

    def __init__(self, folder: Path, package: str) -> None:
        self.folder = folder
        self.log_path = folder / f"{FILE}.log"
        self.session = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        self.recent: deque[Event] = deque(maxlen=EVENTS)
        self.latest_error: Event | None = None
        self.failures: dict[str, Event] = {}  # the last one of each kind of job
        self.unfinished: Event | None = None  # the session before, if it did not end
        self._logger = logging.getLogger(package)
        self._session_path = folder / f"{FILE}_session.json"
        self._log = _File(self.log_path, 3)
        self._log.setFormatter(logging.Formatter(LINE))
        self._events = _File(folder / f"{FILE}_events.jsonl", 1)
        self._events.setFormatter(_JsonFormatter(self))
        self._recorder = _Recorder(self)

    def start(self, *, debug: bool) -> None:
        self.unfinished = self._read_unfinished()
        self._write_session(ended=False)
        for handler in (self._log, self._recorder):
            self._logger.addHandler(handler)
        self.set_debug(debug)
        self._watch_uncaught()
        if self.unfinished is not None:
            self._logger.warning("the session before did not end: %s", self.unfinished)

    def set_debug(self, debug: bool) -> None:
        """With debug logging, details are logged too, more events are kept, and they also go into a file."""
        self._logger.setLevel(logging.DEBUG if debug else logging.INFO)
        self.recent = deque(self.recent, maxlen=DEBUG_EVENTS if debug else EVENTS)
        if debug:
            self._logger.addHandler(self._events)
        else:
            self._logger.removeHandler(self._events)
            self._events.close()

    def job_failed(self, method: str, params: dict[str, Any], error: dict[str, Any], commands: list[list[str]]) -> None:
        """The engine could not do a job; ``commands`` do by hand what it tried."""
        kind, job = _kind(method, params)
        failure = {
            "time": _now(),
            "job": job,
            "file": params.get("source") or params.get("path") or "",
            "message": f"{error.get('code', '')}: {error.get('message', '')}",
            "commands": [shlex.join(command) for command in commands],
        }
        self.failures[kind] = failure
        self._logger.warning("%s failed: %s", job, json.dumps(failure, ensure_ascii=False))

    def finish(self) -> None:
        """Anki ends as it should."""
        self._write_session(ended=True)

    def release_files(self) -> None:
        """Close the files, so that Windows can delete them; the next line opens them again."""
        self._log.close()
        self._events.close()

    def stop(self) -> None:
        for handler in (self._log, self._events, self._recorder):
            self._logger.removeHandler(handler)
            handler.close()

    def _read_unfinished(self) -> Event | None:
        try:
            found = json.loads(self._session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) and found.get("ended") is False else None

    def _write_session(self, *, ended: bool) -> None:
        session = {"session": self.session, "process": os.getpid(), "time": _now(), "ended": ended}
        try:
            self._session_path.write_text(json.dumps(session), encoding="utf-8")
        except OSError as error:
            self._logger.warning("the session is not noted: %s", error)

    def _watch_uncaught(self) -> None:
        """Log the uncaught errors with a line of ours in them; whoever listened before still hears of every one."""
        main, thread = sys.excepthook, threading.excepthook

        def on_main(kind: type[BaseException], error: BaseException, trace: Any) -> None:
            self._uncaught(error)
            main(kind, error, trace)

        def on_thread(args: threading.ExceptHookArgs) -> None:
            if args.exc_value is not None:
                self._uncaught(args.exc_value)
            thread(args)

        sys.excepthook, threading.excepthook = on_main, on_thread

    def _uncaught(self, error: BaseException) -> None:
        folder = str(self.folder)
        if any(frame.filename.startswith(folder) for frame in traceback.extract_tb(error.__traceback__)):
            self._logger.error("uncaught", exc_info=error)


class _File(RotatingFileHandler):
    """A log that is made at its first line. A folder that can't be written is no reason to bother the user."""

    def __init__(self, path: Path, older: int) -> None:
        super().__init__(path, maxBytes=MAX_BYTES, backupCount=older, encoding="utf-8", delay=True)

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802
        pass


class _Recorder(logging.Handler):
    def __init__(self, diagnostics: Diagnostics) -> None:
        super().__init__()
        self._diagnostics = diagnostics

    def emit(self, record: logging.LogRecord) -> None:
        event = _event(record)
        self._diagnostics.recent.append(event)
        if record.levelno >= logging.ERROR:
            self._diagnostics.latest_error = event


class _JsonFormatter(logging.Formatter):
    def __init__(self, diagnostics: Diagnostics) -> None:
        super().__init__()
        self._session = diagnostics.session

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"session": self._session, **_event(record)}, ensure_ascii=False)


_TEXT = logging.Formatter()


def _event(record: logging.LogRecord) -> Event:
    return {
        "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
        "level": record.levelname,
        "source": record.name.partition(".")[2],
        "event": _TEXT.format(record),
    }


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _kind(method: str, params: dict[str, Any]) -> tuple[str, str]:
    """Under which heading the report shows a failed job, and what the job was."""
    steps = params.get("steps") or [{}]
    operation = steps[0].get("op")
    if operation == "denoise":
        algorithm = str(steps[0].get("algorithm"))
        return "voice_only" if algorithm == "voice_only" else "denoise", f"denoise ({algorithm})"
    if operation == "shorten_pauses":
        return "pauses", f"shorten_pauses ({steps[0].get('detector')})"
    return "other", str(operation or method)
