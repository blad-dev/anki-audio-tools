"""How long the engine keeps its models: while an editor shows audio, and 120 s more (SPEC §5.2, P9)."""

from __future__ import annotations

from collections.abc import Callable

KEEP_MS = 120_000
CHECK_MS = 10_000


# Besides the editors, what still needs the models loaded: an open Batch window (SPEC §5.2).
HOLDERS: set[object] = set()


class ModelKeeper:
    """Frees the engine's models once nothing has needed them for ``KEEP_MS``. It checks only while there are any."""

    def __init__(
        self,
        needed: Callable[[], bool],
        release: Callable[[], None],
        schedule: Callable[[int, Callable[[], None]], None],
    ) -> None:
        self._needed = needed
        self._release = release
        self._schedule = schedule
        self._unneeded_ms = 0
        self._watching = False

    def used(self) -> None:
        """A model is being loaded or used."""
        self._unneeded_ms = 0
        if not self._watching:
            self._watching = True
            self._schedule(CHECK_MS, self._check)

    def _check(self) -> None:
        self._unneeded_ms = 0 if self._needed() else self._unneeded_ms + CHECK_MS
        if self._unneeded_ms >= KEEP_MS:
            self._watching = False
            self._release()
        else:
            self._schedule(CHECK_MS, self._check)
