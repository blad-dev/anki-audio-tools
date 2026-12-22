"""The folders that keep every stage of a Shorten Pauses run (F-OPS-11): their names, and their end after 30 days
(SPEC C3)."""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path, PureWindowsPath

FOLDER = "aqe_artifacts"
KEPT_SECONDS = 30 * 86_400
CLEANING_SECONDS = 86_400
ASKED_SECONDS = 3600
# Its modification time says when the folders were last cleaned up.
CLEANED = ".cleaned"

_NAME_MAX = 255
_WINDOWS_PATH_MAX = 259
_LONGEST_FILE = "04_detected_pause_intervals.json"
_RUN = re.compile(r".+__\d{8}_\d{6}_\d{6}_[0-9a-f]{8}")
TOO_LONG = (
    "Pause-removal support artifact path is too long for Windows. "
    "Shorten the source audio filename or use a shorter Anki/add-on path."
)


def new_run(
    root: Path, filename: str, *, now: datetime | None = None, token: str | None = None, windows: bool = os.name == "nt"
) -> Path:
    """A folder for one run on ``filename``; the engine makes it. ValueError where Windows could not hold its files."""
    suffix = f"__{now or datetime.now():%Y%m%d_%H%M%S_%f}_{token or uuid.uuid4().hex[:8]}"
    longest = _NAME_MAX
    if windows:
        longest = min(longest, _WINDOWS_PATH_MAX - len(str(PureWindowsPath(root))) - 2 - len(_LONGEST_FILE))
        if longest <= len(suffix):
            raise ValueError(TOO_LONG)
    return root / f"{_safe(Path(filename).stem)[: longest - len(suffix)]}{suffix}"


def _safe(stem: str) -> str:
    safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in stem)
    return "_".join(part for part in safe.split("_") if part) or "audio"


_asked: float | None = None


def start_clean_up(root: Path) -> None:
    """Run ``clean_up`` in a thread. Asked again within the hour it does nothing: starting a thread beside an engine
    that has all the cores keeps the main thread waiting (P7)."""
    global _asked
    now = time.monotonic()
    if _asked is not None and now - _asked < ASKED_SECONDS:
        return
    _asked = now
    threading.Thread(target=clean_up, args=(root,), name="snappy-clean-up", daemon=True).start()


def clean_up(root: Path, now: float | None = None) -> int:
    """Delete the run folders older than 30 days, at most once a day; how many went. Only what ``new_run`` named."""
    now = time.time() if now is None else now
    if not root.is_dir():
        return 0
    marker = root / CLEANED
    try:
        if 0 <= now - marker.stat().st_mtime < CLEANING_SECONDS:
            return 0
    except OSError:
        pass  # never cleaned
    marker.touch()
    os.utime(marker, (now, now))
    gone = 0
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir() or not _RUN.fullmatch(folder.name):
            continue
        if now - folder.stat().st_mtime > KEPT_SECONDS:
            shutil.rmtree(folder, ignore_errors=True)
            gone += not folder.exists()
    return gone
