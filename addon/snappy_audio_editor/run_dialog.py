"""What the Batch and Export windows share: a run over the browser's notes in Anki's background, its progress, log and
end (F-BAT-06)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from aqt import mw

from . import runtime
from .errors import AQE_BATCH_INVALID_REQUEST
from .models import HOLDERS

if TYPE_CHECKING:
    from concurrent.futures import Future

    from .contracts import RunEndEvent, RunProgressEvent
    from .dialog_host import HostDialog

logger = logging.getLogger(__name__)


class RunController:
    """One window's run. ``begin`` says what to run, ``finished`` gets what it returned."""

    canceling = ""  # what the log says about a cancel
    failed = "{error}"

    def __init__(self, browser: Any, note_ids: list[int]) -> None:
        self.browser = browser
        self.note_ids = note_ids
        self.lines: list[str] = []  # the whole log, for Copy Log
        self.running = False
        self.finished = False
        self._dialog: HostDialog = cast("HostDialog", None)  # from the first command on
        self._canceled = threading.Event()
        self._lock = threading.Lock()
        self._waiting: RunProgressEvent | None = None  # the page has not been told this yet
        HOLDERS.add(self)

    def begin(self, command: Any) -> Callable[[], Any]:
        """The work, for a thread of Anki's. ValueError says what is still to choose."""
        raise NotImplementedError

    def asks(self, result: Any) -> bool:
        """Whether the work, instead of running, came back with a question, which the page now shows."""
        return False

    def end(self, result: Any) -> str:
        """After the run, on the main thread: its summary."""
        raise NotImplementedError

    def on_command(self, dialog: HostDialog, command: Any) -> None:
        name, self._dialog = command["cmd"], dialog
        if name == "cancel" and self.running:
            self._cancel()
        elif name == "copy-log":
            from aqt.qt import QApplication

            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText("\n".join(self.lines))
        elif name == "close":
            dialog.reject()
        elif name.endswith("-start") and not self.running and not self.finished:
            self._start(command)

    def on_close(self) -> None:
        if self.running:
            self._cancel()
        HOLDERS.discard(self)

    def canceled(self) -> bool:
        return self._canceled.is_set()

    def _cancel(self) -> None:
        if not self._canceled.is_set():
            self._canceled.set()
            self.lines.append(self.canceling)

    def _start(self, command: Any) -> None:
        self.lines.clear()
        self._canceled.clear()  # by a click that came as the run asked its question
        try:
            work = self.begin(command)
        except ValueError as error:
            self._stop(str(error), again=True)
            return
        except Exception as error:  # else the page waits for ever: the folder for new files cannot be made, perhaps
            logger.exception("the run did not start")
            self._stop(self.failed.format(error), again=True)
            return
        self.running = True
        assert mw is not None
        mw.taskman.run_in_background(work, runtime.main_thread_work("run_done")(self._done))

    def log(self, line: str, processed: int, total: int, failures: int, text: str = "") -> None:
        """From the run's thread. The page is told as fast as the main thread gets to it, not once per line (P7)."""
        logger.info("%s", line)
        with self._lock:
            self.lines.append(line)
            told = self._waiting is None
            lines = [] if self._waiting is None else self._waiting["lines"]
            self._waiting = {
                "type": "progress",
                "processed": processed,
                "total": total,
                "failures": failures,
                "text": text,
                "lines": [*lines, line],
            }
        if told:
            runtime.run_on_main(self._tell)

    def _tell(self) -> None:
        with self._lock:
            event, self._waiting = self._waiting, None
        if event is not None and self._dialog.controller is self:
            self._dialog.send(event)

    def _done(self, future: Future[Any]) -> None:
        self._tell()
        self.running = False
        try:
            result = future.result()
            if self.asks(result):
                return
            self.finished = True
            summary = self.end(result)
        except Exception as error:
            logger.exception("the run failed")
            self.finished = True
            self._stop(self.failed.format(error))
            return
        self._stop(summary, code=None)

    def _stop(self, text: str, *, again: bool = False, code: str | None = AQE_BATCH_INVALID_REQUEST) -> None:
        self.lines.append(text)  # as the page does
        if self._dialog.controller is self:
            event: RunEndEvent = {"type": "end", "text": text, "again": again}
            if code is not None:
                event["code"] = code
            self._dialog.send(event)
