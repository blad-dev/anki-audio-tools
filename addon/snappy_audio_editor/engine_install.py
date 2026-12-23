"""Fetch the engine pack and put it in place (F-RUN-01, SPEC §7). Pure: no Anki; everything here blocks, so it runs on
a thread of its own.

`engine.lock.json` says which pack belongs to this version of the add-on and what its sha256 is, so whatever a server
or a user's file holds, only that pack is ever run."""

from __future__ import annotations

import errno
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

from .errors import why_no_connection
from .l10n import tr

CHUNK = 1 << 18
TIMEOUT_SECONDS = 30.0
PAUSES = (1.0, 3.0, 10.0)
MANIFEST = "manifest.json"
HELD_PAUSE = 0.2
UNPACKED = 2  # an unpacked engine takes at most so many times the pack's size
ZIP = b"PK\x03\x04"
logger = logging.getLogger(__name__)


class InstallError(Exception):
    """Why the engine is not installed, for the user."""


class StoppedError(Exception):
    """Anki is closing; the next session goes on with the download."""


class _DiskError(Exception):
    """The download cannot be written."""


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
    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
        if file is None:
            _install_download(pack, folder, tell, pauses, swapping, stopped)
        elif file.stat().st_size != pack.size or _sha256(file) != pack.sha256:
            raise InstallError(tr("This file is not the audio engine for this version of the add-on."))
        else:
            _unpack(file, folder, swapping)
    except OSError as error:
        raise InstallError(tr("The audio engine could not be installed: {0}", error)) from error


def _install_download(
    pack: Pack,
    folder: Path,
    tell: Percent,
    pauses: Sequence[float],
    swapping: Callable[[], AbstractContextManager[None]],
    stopped: Callable[[], bool],
) -> None:
    part = part_file(folder)
    try:
        in_parts = _download(pack, part, tell, pauses, stopped)
        if _sha256(part) != pack.sha256 and in_parts:  # the parts are of different files: all of it once more
            part.unlink()
            _download(pack, part, tell, pauses, stopped)
        if _sha256(part) != pack.sha256:
            raise InstallError(tr("The downloaded audio engine is damaged."))
        _unpack(part, folder, swapping)
    except _DiskError as error:
        _forget(part)
        raise InstallError(tr("The audio engine could not be installed: {0}", error)) from error
    except (InstallError, OSError):
        if _size(part) >= pack.size:  # a shorter one is gone on with next time
            _forget(part)
        raise
    _forget(part)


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


def _size(part: Path) -> int:
    return part.stat().st_size if part.exists() else 0


def _forget(part: Path) -> None:
    with suppress(OSError):  # Windows keeps what a virus scanner reads; `remove_others` takes it later
        part.unlink(missing_ok=True)


def _download(pack: Pack, part: Path, tell: Percent, pauses: Sequence[float], stopped: Callable[[], bool]) -> bool:
    """Bring ``part`` to the pack's size; whether it was put together from more than one answer."""
    told, tries, in_parts = -1, 0, False

    def progress(size: int) -> None:
        nonlocal told
        percent = min(100, size * 100 // max(1, pack.size))
        if percent > told:
            told = percent
            tell(percent)

    longest = _size(part)
    while True:
        size = _size(part)
        if size > pack.size:
            part.unlink()
            size = 0
        progress(size)
        in_parts = in_parts or size > 0
        try:
            if size < pack.size:
                _check_room(pack, part, size)
                _fetch(pack, part, size, progress, stopped)
            if _size(part) >= pack.size:
                return in_parts
            raise OSError("the connection ended early")
        except (OSError, http.client.HTTPException) as error:
            logger.warning("the audio engine's download stopped: %s", error)
            if (size := _size(part)) > longest:  # only the tries that brought nothing count
                longest, tries = size, 0
            if tries == len(pauses):
                raise InstallError(tr("The audio engine could not be downloaded: {0}", _reason(error))) from error
        _wait(pauses[tries], stopped)
        tries += 1


def _reason(error: Exception) -> object:
    if isinstance(error, urllib.error.URLError) and not isinstance(error, urllib.error.HTTPError):
        return why_no_connection(error)
    return error


def _check_room(pack: Pack, part: Path, size: int) -> None:
    """A full disk is Anki's trouble too: nothing is fetched that cannot be unpacked."""
    if shutil.disk_usage(part.parent).free < pack.size - size + UNPACKED * pack.size:
        raise _DiskError(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)))


def _wait(seconds: float, stopped: Callable[[], bool]) -> None:
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        if stopped():
            raise StoppedError
        time.sleep(min(0.2, left))


def _fetch(pack: Pack, part: Path, size: int, progress: Percent, stopped: Callable[[], bool]) -> None:
    request = urllib.request.Request(pack.url, headers={"User-Agent": "snappy-audio-editor/2"})
    if size:
        request.add_header("Range", f"bytes={size}-")
    try:
        # an opener of its own: urlopen keeps the proxy settings of the first request until Anki is restarted
        answer = urllib.request.build_opener().open(request, timeout=TIMEOUT_SECONDS)  # nosec B310 - the lock's address
    except urllib.error.HTTPError as error:
        if error.code == 416:
            part.unlink(missing_ok=True)  # the server's file has no such part
        raise
    with answer:
        start = b""
        if answer.status != 206:  # the server sends all of it
            size, start = 0, answer.read(len(ZIP))
            if start and start != ZIP:
                raise OSError("the server sent something else, perhaps the sign-in page of this network")
        elif not answer.headers.get("Content-Range", "").startswith(f"bytes {size}-"):
            part.unlink(missing_ok=True)
            raise OSError("the server sent another part")
        if size or start:
            _save(answer, part, size, start, pack.size, progress, stopped)


def _save(
    answer: http.client.HTTPResponse,
    part: Path,
    size: int,
    data: bytes,
    wanted: int,
    progress: Percent,
    stopped: Callable[[], bool],
) -> None:
    """Write ``data`` and what follows it to ``part``, behind its first ``size`` bytes, as it comes."""
    try:
        out = part.open("ab" if size else "wb", buffering=0)
    except OSError as error:
        raise _DiskError(error) from error
    with out:
        while data := data or answer.read1(CHUNK):  # what is there already, not a full CHUNK: a stop is noticed at once
            try:
                left = memoryview(data)
                while left:
                    left = left[out.write(left) :]
            except OSError as error:
                raise _DiskError(error) from error
            size += len(data)
            data = b""
            progress(size)
            if stopped():
                raise StoppedError
            if size > wanted:
                return  # it is not the pack, whatever else comes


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
