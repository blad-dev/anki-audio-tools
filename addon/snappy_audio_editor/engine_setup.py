"""When the engine is fetched, repaired or taken from a file, and what the user reads meanwhile (F-RUN-01, SPEC §7).
Pure: no Anki; the work runs on threads of its own."""

from __future__ import annotations

import itertools
import logging
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, wait
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from .engine_install import InstallError, StoppedError, install, intact, load_pack, remove_others
from .l10n import tr

RETRY_SECONDS = (60.0, 300.0, 900.0)
READY_SECONDS = 60.0
Tell = Callable[[int, str], None]
logger = logging.getLogger(__name__)


class Engine(Protocol):
    state: str

    def start(self) -> None: ...
    def halt(self) -> None: ...


class EngineSetup:
    """``note``: why the engine cannot work yet, or "" once it is installed; ``on_note`` hears of each change."""

    def __init__(
        self,
        binary: Path,
        lock: Path,
        target: str,
        *,
        engine: Callable[[], Engine],
        on_note: Callable[[str], None],
        retry_seconds: tuple[float, ...] = RETRY_SECONDS,
    ) -> None:
        self.binary, self._folder = binary, binary.parent
        self._lock, self._target = lock, target
        self._engine, self._on_note = engine, on_note
        self._retry_seconds = retry_seconds
        self.note = ""
        self._downloading, self._swap = threading.Lock(), threading.Lock()
        self._closing = threading.Event()
        self._give_way = threading.Event()  # the user's file was faster than the download

    def ensure(self) -> bool:
        """Whether the engine is there; if not, it is fetched, again and again until it is."""
        if self.binary.is_file():
            return True
        self._say(tr("Downloading audio engine… {0}%", 0))
        threading.Thread(target=self._fetch, name="snappy-engine-install", daemon=True).start()
        return False

    def repair(self, tell: Tell) -> str:
        """Fetch the engine again unless every file is what it should be; what to say then."""
        tell(0, tr("Checking the audio engine"))
        whole = intact(self._folder)
        if not whole:
            self._apart(lambda: self._download(tell))
        self._started()
        return tr("The audio engine has no damaged files.") if whole else tr("The audio engine is installed.")

    def from_file(self, file: Path, tell: Tell) -> str:
        """Install the pack the user has downloaded; a download of ours that still runs is of no use then."""
        tell(0, tr("Checking the audio engine"))
        self._install(file, tell)
        self._give_way.set()
        self._started()
        return tr("The audio engine is installed.")

    def close(self) -> None:
        self._closing.set()

    def _apart(self, work: Callable[[], None]) -> None:
        """Do ``work`` on a thread Anki does not wait for when it closes, as it waits for the caller's: a silent
        server would hold it for half a minute."""
        future: Future[None] = Future()

        def run() -> None:
            try:
                future.set_result(work())
            except Exception as error:
                future.set_exception(error)

        threading.Thread(target=run, name="snappy-engine-repair", daemon=True).start()
        while not wait([future], 0.2).done:
            if self._closing.is_set():
                raise StoppedError
        future.result()

    def _fetch(self) -> None:
        for pause in itertools.chain(self._retry_seconds, itertools.repeat(self._retry_seconds[-1])):
            try:
                self._download(lambda percent, text: None)
                self._started()
                return
            except StoppedError:
                return
            except InstallError as error:
                logger.warning("%s", error)
                if self._closing.is_set():
                    return
                if self.binary.is_file():
                    return  # it is there but does not start: its state says so
                self._say(str(error))
            if self._closing.wait(pause) or self.binary.is_file():
                return

    def _download(self, tell: Tell) -> None:
        with self._downloading:
            self._give_way.clear()
            self._install(None, tell)

    def _install(self, file: Path | None, tell: Tell) -> None:
        def percent(done: int) -> None:
            text = tr("Downloading audio engine… {0}%", done)
            tell(done, text)
            if not self.binary.is_file():
                self._say(text)

        install(
            load_pack(self._lock, self._target),
            self._folder,
            percent,
            file=file,
            swapping=self._swapping,
            stopped=lambda: self._closing.is_set() or self._give_way.is_set(),
        )
        logger.info("the engine is installed in %s", self._folder)
        self._say("")

    @contextmanager
    def _swapping(self) -> Iterator[None]:
        with self._swap:
            engine = self._engine()
            engine.halt()  # Windows replaces no program that runs
            try:
                yield
            finally:
                if self.binary.is_file():
                    engine.start()

    def _started(self) -> None:
        """Wait for the engine's first word; the older ones go once this one works."""
        engine = self._engine()
        engine.start()
        until = time.monotonic() + READY_SECONDS
        while engine.state != "ready":
            if engine.state in ("missing", "mismatch", "failed", "stopped") or time.monotonic() > until:
                raise InstallError(tr("The audio engine does not start."))
            if self._closing.is_set():
                raise StoppedError
            time.sleep(0.05)
        remove_others(self._folder)

    def _say(self, note: str) -> None:
        if note != self.note:
            self.note = note
            self._on_note(note)
