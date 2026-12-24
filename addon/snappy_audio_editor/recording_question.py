"""Whether a long recording is still wanted (SPEC C40): a line in the window it runs in. When to ask, and what becomes
of a recording nobody answers for, is ``recording.Reminder``'s."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from aqt.qt import QApplication, QPushButton, QWidget, qconnect

from . import recording
from .l10n import tr
from .recordings_offer import Line

_shown: Question | None = None


class Question(Line):
    def __init__(self, window: QWidget, text: str, used: Callable[[], None], stop: Callable[[], None]) -> None:
        self.used, self.stop = QPushButton(tr("I am still using it")), QPushButton(tr("Stop recording"))
        super().__init__(window, text, self.used, self.stop)
        qconnect(self.used.clicked, used)
        qconnect(self.stop.clicked, stop)


def reminder(config: dict[str, Any], window: Callable[[], Any], stop: Callable[[int | None], None]) -> Any | None:
    """For a recording that starts now, as the settings say; None: they want no question. ``stop`` ends it, and gets its
    minutes when it ends by itself."""
    if config.get(recording.REMIND) is False:
        return None
    patience = recording.patience(config)
    began = time.monotonic()

    def minutes() -> int:
        return round((time.monotonic() - began) / recording.MINUTE)

    def ask() -> None:
        global _shown
        if (over := window()) is None:
            return
        text = tr(
            "Recording for {0} min. Are you still using it? Without an answer it stops in {1} min.",
            minutes(),
            f"{patience.stop / recording.MINUTE:g}",
        )
        _shown = Question(over, text, lambda: made.still_used(time.monotonic()), lambda: stop(None))
        QApplication.alert(over)

    def gone() -> None:
        from PyQt6 import sip

        global _shown
        line, _shown = _shown, None
        if line is not None and not sip.isdeleted(line):
            line.hide()
            line.deleteLater()

    made = recording.Reminder(patience, began, ask, lambda: stop(minutes()), gone)
    return made
