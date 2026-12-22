"""Fetch the engine pack and put it in place (F-RUN-01, SPEC §7). Pure: no Anki; everything here blocks, so it runs on
a thread of its own.

`engine.lock.json` says which pack belongs to this version of the add-on and what its sha256 is, so whatever a server
or a user's file holds, only that pack is ever run."""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext, suppress
from pathlib import Path
from typing import NamedTuple

from .l10n import tr

CHUNK = 1 << 18
TIMEOUT_SECONDS = 30.0
PAUSES = (1.0, 3.0, 10.0)
MANIFEST = "manifest.json"
HELD_PAUSE = 0.2
logger = logging.getLogger(__name__)


class InstallError(Exception):
    """Why the engine is not installed, for the user."""


class StoppedError(Exception):
    """Anki is closing; the next session goes on with the download."""


class Pack(NamedTuple):
    url: str
    size: int
    sha256: str


Percent = Callable[[int], None]


def load_pack(lock: Path, target: str) -> Pack:
    packs = json.loads(lock.read_text(encoding="utf-8"))["packs"]
    if target not in packs:
        raise InstallError(tr("There is no audio engine for this computer ({0}).", target))
    return Pack(packs[target]["url"], packs[target]["size"], packs[target]["sha256"])


def part_file(folder: Path) -> Path:
    """What has been downloaded so far."""
    return folder.with_name(f"{folder.name}.zip.part")


def install(
    pack: Pack,
    folder: Path,
    tell: Percent,
    *,
    file: Path | None = None,
    pauses: Sequence[float] = PAUSES,
    swapping: Callable[[], AbstractContextManager[None]] = nullcontext,
    stopped: Callable[[], bool] = lambda: False,
) -> None:
    """Put ``pack`` into ``folder``, in place of what is there: from ``file`` if the user has it, else downloaded.
    ``swapping`` surrounds the moment the checked files take the place of what is there."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    if file is not None:
        if file.stat().st_size != pack.size or _sha256(file) != pack.sha256:
            raise InstallError(tr("This file is not the audio engine for this version of the add-on."))
        _unpack(file, folder, swapping)
        return
    part = part_file(folder)
    _download(pack, part, tell, pauses, stopped)
    try:
        if _sha256(part) != pack.sha256:
            raise InstallError(tr("The downloaded audio engine is damaged."))
        _unpack(part, folder, swapping)
    finally:
        part.unlink(missing_ok=True)


def intact(folder: Path) -> bool:
    """Every file is there and is what the pack held."""
    try:
        _check(folder)
    except (InstallError, OSError):
        return False
    return True


def remove_others(folder: Path) -> None:
    """Delete the older engines beside ``folder``, and what a stopped install left."""
    for path in folder.parent.iterdir():
        if path == folder:
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            with suppress(OSError):  # Windows keeps what a stalled download still has open
                path.unlink(missing_ok=True)


def _download(pack: Pack, part: Path, tell: Percent, pauses: Sequence[float], stopped: Callable[[], bool]) -> None:
    told = -1

    def progress(size: int) -> None:
        nonlocal told
        percent = min(100, size * 100 // max(1, pack.size))
        if percent > told:
            told = percent
            tell(percent)

    for attempt in range(len(pauses) + 1):
        size = part.stat().st_size if part.exists() else 0
        if size > pack.size:
            part.unlink()
            size = 0
        progress(size)
        try:
            if size < pack.size:
                _fetch(pack.url, part, size, progress, stopped)
            if part.stat().st_size >= pack.size:
                return
            raise OSError("the connection ended early")
        except (OSError, http.client.HTTPException) as error:
            logger.warning("the audio engine's download stopped: %s", error)
            if attempt == len(pauses):
                raise InstallError(tr("The audio engine could not be downloaded: {0}", error)) from error
        _wait(pauses[attempt], stopped)


def _wait(seconds: float, stopped: Callable[[], bool]) -> None:
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        if stopped():
            raise StoppedError
        time.sleep(min(0.2, left))


def _fetch(url: str, part: Path, size: int, progress: Percent, stopped: Callable[[], bool]) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "snappy-audio-editor/2"})
    if size:
        request.add_header("Range", f"bytes={size}-")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:  # nosec B310 - the lock's own address
        if answer.status != 206:
            size = 0  # the server sends all of it
        with part.open("ab" if size else "wb") as out:
            while data := answer.read(CHUNK):
                out.write(data)
                size += len(data)
                progress(size)
                if stopped():
                    raise StoppedError


def _unpack(file: Path, folder: Path, swapping: Callable[[], AbstractContextManager[None]]) -> None:
    stem = f"{folder.name}.{threading.get_ident()}"  # a download may end while the user's file is unpacked
    fresh, old = folder.with_name(f"{stem}.new"), folder.with_name(f"{stem}.old")
    for leftover in (fresh, old):
        shutil.rmtree(leftover, ignore_errors=True)
    try:
        with zipfile.ZipFile(file) as pack:
            for name in pack.namelist():
                if re.search(r"^[/\\]|:|\\|(^|/)\.\.(/|$)", name):
                    raise InstallError(tr("The downloaded audio engine is damaged."))
            pack.extractall(fresh)  # nosec B202 - the names are checked, and the file is the lock's
        _check(fresh)
        for path in fresh.glob("snappy-engine*"):
            path.chmod(0o755)
        with swapping():
            if folder.exists():
                _move(folder, old)
            try:
                _move(fresh, folder)
            except OSError:
                if old.exists():
                    _move(old, folder)
                raise
    except (zipfile.BadZipFile, OSError) as error:
        raise InstallError(tr("The audio engine could not be installed: {0}", error)) from error
    finally:
        for leftover in (fresh, old):
            shutil.rmtree(leftover, ignore_errors=True)


def _move(folder: Path, target: Path) -> None:
    """Windows refuses while any program reads a file in ``folder``, as virus scanners do right after the unpacking."""
    for _ in range(25):
        with suppress(PermissionError):
            return os.replace(folder, target)
        time.sleep(HELD_PAUSE)
    os.replace(folder, target)


def _check(folder: Path) -> None:
    damaged = InstallError(tr("The downloaded audio engine is damaged."))
    try:
        files = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError) as error:
        raise damaged from error
    found = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()} - {MANIFEST}
    if found != set(files) or any(_sha256(folder / name) != wanted for name, wanted in files.items()):
        raise damaged


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
