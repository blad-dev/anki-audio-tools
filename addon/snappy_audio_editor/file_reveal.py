"""Folder: show a media file in the system file manager (F-TB-08), as the original's file_reveal.py."""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess  # nosec B404
from collections.abc import Callable
from pathlib import Path

from .l10n import tr

logger = logging.getLogger(__name__)

OPEN_FAILED = tr("Could not open the containing folder.")


class RevealError(Exception):
    """The file manager could not be started."""


def reveal_command(path: Path, system: str, which: Callable[[str], str | None]) -> tuple[str, ...] | None:
    """The program that shows ``path``; None where only Qt can open its folder."""
    if system == "Darwin":
        return ("open", "-R", str(path))
    if system == "Windows":
        return ("explorer.exe", "/select,", str(path))
    xdg_open = which("xdg-open")
    return (xdg_open, str(path.parent)) if xdg_open else None


def reveal(path: Path) -> None:
    """Show ``path`` in the file manager; FileNotFoundError if it is gone, RevealError if nothing opened."""
    if not path.is_file():
        raise FileNotFoundError(path)
    resolved = path.resolve()
    command = reveal_command(resolved, platform.system(), shutil.which)
    if command is None:
        if not _open_with_qt(str(resolved.parent)):
            raise RevealError(OPEN_FAILED)
        return
    logger.info("reveal | command=%r", command)
    try:
        subprocess.Popen(command)  # nosec B603
    except OSError as exc:
        raise RevealError(OPEN_FAILED) from exc


def _open_with_qt(folder: str) -> bool:
    try:
        from aqt.qt import QDesktopServices, QUrl

        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
    except Exception as exc:  # Qt is missing or refused: the caller reports it
        logger.info("Qt folder open failed: %s", exc)
        return False
