"""Files go to the trash of Anki's media. Windows moves no file that is open, and Anki's media server has one open for
as long as a page loads it: a file that cannot go at once is tried again a moment later.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from aqt import mw

if TYPE_CHECKING:
    from concurrent.futures import Future

PAUSES_MS = (200, 500, 1000, 2000, 4000)
logger = logging.getLogger(__name__)


class _Attempt(NamedTuple):
    moved: int
    held: list[str]
    error: Exception | None


def _attempt(col: Any, names: list[str], used_stay: bool) -> _Attempt:
    from anki.errors import BackendIOError

    moved, held, error = 0, [], None
    folder = Path(col.media.dir())
    for name in names:  # one by one: Anki leaves out all that follow a missing one
        if (used_stay and col.find_notes(f'"{name}"')) or not (folder / name).exists():
            continue
        try:
            col.media.trash_files([name])
            moved += 1
        except BackendIOError as failure:
            held.append(name)
            error = error or failure
    return _Attempt(moved, held, error)


def _log(error: Exception) -> None:
    logger.warning("not moved to the trash of Anki's media: %s", error)


def move(
    names: Iterable[str],
    *,
    used_stay: bool = False,
    done: Callable[[int], object] = lambda _count: None,
    failed: Callable[[Exception], object] = _log,
) -> None:
    """Move the files ``names``, then tell ``done`` how many, or ``failed`` why one is still there. ``used_stay``: not
    those that a note uses; one that is tried again stays in any case if a note has it by then."""
    pauses = iter(PAUSES_MS)
    moved = 0

    def attempt(left: list[str], used_stay: bool) -> None:
        if mw is None or mw.col is None:  # Anki closes
            return
        col = mw.col
        mw.taskman.run_in_background(lambda: _attempt(col, left, used_stay), over)

    def over(future: Future[_Attempt]) -> None:
        nonlocal moved
        try:
            result = future.result()
        except Exception as error:
            failed(error)
            return
        moved += result.moved
        if result.error is None:
            done(moved)
        elif mw is not None and (pause := next(pauses, None)) is not None:
            mw.progress.single_shot(pause, lambda: attempt(result.held, True))
        else:
            failed(result.error)

    attempt(list(names), used_stay)
