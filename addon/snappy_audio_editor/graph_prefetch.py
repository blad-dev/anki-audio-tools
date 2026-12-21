"""Analyze a shown clip before Graph is clicked, so that click finds the result in the engine's cache (P5).

Pure Python, no Anki imports; everything here runs on the main thread. Only short clips, only once the note has
stayed shown for a moment, and only on the engine's background lane. What becomes obsolete is cancelled.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from .contracts import GraphSettings
    from .engine_client import EngineClient

DELAY_MS = 300
MAX_DURATION_MS = 10_000


class Timer(Protocol):
    """A single-shot QTimer whose timeout calls ``GraphPrefetch.fire``."""

    def start(self, msec: int, /) -> None: ...

    def stop(self) -> None: ...


class GraphPrefetch:
    """One editor's analyses ahead of the click, by file path."""

    def __init__(self, client: Callable[[], EngineClient], timer: Timer) -> None:
        self._client = client
        self._timer = timer
        self._waiting: dict[str, GraphSettings] = {}
        self._running: dict[str, int] = {}

    def add(self, path: str, settings: GraphSettings) -> None:
        """Analyze ``path`` once the delay has passed without another ``add``."""
        self.drop(path)
        self._waiting[path] = settings
        self._timer.start(DELAY_MS)

    def drop(self, path: str) -> None:
        """The file is no longer shown, or the user's own request takes over."""
        self._waiting.pop(path, None)
        request_id = self._running.pop(path, None)
        if request_id is not None:
            self._client().cancel(request_id)

    def clear(self) -> None:
        self._timer.stop()
        for path in [*self._waiting, *self._running]:
            self.drop(path)

    def fire(self) -> None:
        waiting, self._waiting = self._waiting, {}
        for path, settings in waiting.items():
            self._probe(path, settings)

    def _probe(self, path: str, settings: GraphSettings) -> None:
        def probed(reply: dict[str, Any]) -> None:
            if self._running.get(path) != request_id:
                return  # cancelled while the reply was on its way
            del self._running[path]
            duration_ms = (reply.get("ok") or {}).get("duration_ms")
            if isinstance(duration_ms, int) and duration_ms <= MAX_DURATION_MS:
                self._analyze(path, settings)

        request_id = self._client().request("probe", {"path": path}, callback=probed, lane="background")
        self._running[path] = request_id

    def _analyze(self, path: str, settings: GraphSettings) -> None:
        def analyzed(_reply: dict[str, Any]) -> None:  # the engine keeps the result; a failure shows on the click
            if self._running.get(path) == request_id:
                del self._running[path]

        params = {"path": path, "settings": settings}
        request_id = self._client().request("analyze", params, callback=analyzed, lane="background")
        self._running[path] = request_id
