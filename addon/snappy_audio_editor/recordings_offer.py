"""The user's own recordings stay in the media folder, and Anki would sync them. After the user has left a note with new
ones, a line in Anki's window offers to move those files to the trash of Anki's media (SPEC C27).
"""

from __future__ import annotations

import logging
from typing import Any

from aqt import mw
from aqt.qt import QFrame, QHBoxLayout, QLabel, QPushButton, QTimer, QWidget, qconnect

from . import runtime
from .l10n import tr

SHOWN_MS = 15_000
MARGIN = 24
STYLE = "#sae-recordings {{ background: {0}; border: 1px solid {1}; border-radius: 8px; }}"
logger = logging.getLogger(__name__)
_shown: Offer | None = None


class Offer(QFrame):
    """The line, at the bottom of ``window``. Unanswered it goes away, and the recordings stay."""

    def __init__(self, window: QWidget, names: set[str]) -> None:
        super().__init__(window)
        self.names = names
        self.over = window
        self.setObjectName("sae-recordings")
        colors = self.palette()
        self.setStyleSheet(STYLE.format(colors.window().color().name(), colors.highlight().color().name()))
        self.setAutoFillBackground(True)
        self.trash, self.keep = QPushButton(tr("Move to trash")), QPushButton(tr("Keep"))
        self.trash.setToolTip(tr("{0} brings them back.", _check_media()))
        qconnect(self.trash.clicked, self._trash)
        qconnect(self.keep.clicked, self.leave)
        layout = QHBoxLayout(self)
        layout.addWidget(QLabel(tr("Your recordings on the last note: {0}. Move them to Anki's trash?", len(names))))
        layout.addWidget(self.trash)
        layout.addWidget(self.keep)
        self.adjustSize()
        self.move(max(0, (window.width() - self.width()) // 2), max(0, window.height() - self.height() - MARGIN))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        qconnect(self._timer.timeout, self.leave)
        self._timer.start(SHOWN_MS)
        self.show()
        self.raise_()

    def leave(self) -> None:
        global _shown
        if _shown is self:
            _shown = None
        self._timer.stop()
        self.hide()
        self.deleteLater()

    def _trash(self) -> None:
        self.leave()
        trash(self.names, self.over)


def _check_media() -> str:
    """Where Anki brings files back from its trash, as its menu says it."""
    from aqt.utils import tr as anki

    return f"{anki.qt_accel_tools()} → {anki.qt_accel_check_media()}".replace("&", "")


def offer(names: set[str], window: Any) -> None:
    """Ask about ``names`` once the note is gone. ``window``: where the note was; Anki's own if it closes too."""
    if mw is None or mw.col is None:  # Anki closes
        return
    mw.progress.single_shot(0, runtime.main_thread_work("recordings_offer")(lambda: _show(names, window)), False)


def _show(names: set[str], window: Any) -> None:
    from PyQt6 import sip

    global _shown
    if mw is None or mw.col is None:
        return
    if _shown is not None and not sip.isdeleted(_shown):  # the ones before it are not answered yet
        names = names | _shown.names
        _shown.leave()
    if window is None or sip.isdeleted(window) or not window.isVisible():
        window = mw
    _shown = Offer(window, names)


def trash(names: set[str], window: QWidget) -> None:
    """Move the files to the trash of Anki's media, but none that a note uses."""
    from aqt.operations import QueryOp
    from aqt.utils import tooltip

    def move(col: Any) -> int:
        unused = [name for name in sorted(names) if not col.find_notes(f'"{name}"')]
        if unused:
            col.media.trash_files(unused)
        return len(unused)

    def done(count: int) -> None:
        logger.debug("%s of %s recordings moved to the trash", count, len(names))
        text = tr("Moved to Anki's trash: {0}. {1} brings them back.", count, _check_media())
        tooltip(text, parent=window)

    QueryOp(parent=window, op=move, success=done).run_in_background()
