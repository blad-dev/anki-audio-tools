"""What editor.py needs of an editor that is not Anki's classic one: the review screen's, and Anki's new one."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any


class StandIn(ABC):
    note: Any | None  # the note shown, with its fields as they are; None: nothing may be changed now

    @property
    @abstractmethod
    def web(self) -> Any:
        """Anki's web view with the page."""

    @abstractmethod
    def when_current(self, work: Callable[[], object], *, typed: bool) -> None:
        """Do ``work`` once ``note`` has what the page and the collection have; ``typed``: the user has just typed."""

    @abstractmethod
    def write(self) -> None:
        """Store ``note``, whose field has just been changed, and show it."""
