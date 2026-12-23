"""Which of the C libraries that open the users' files have a newer fix release than the one pinned in sources.lock.

GitHub warns about Rust, npm and Python packages by itself (Dependabot alerts); it does not know these archives.
`python scripts/dev.py outdated`, every week in weekly.yml: it fails when one is behind."""

from __future__ import annotations

import re
import subprocess  # nosec B404
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / "engine/third_party/sources.lock"
# Name in sources.lock: where its versions are, and how many leading numbers have to stay. A new minor version of FFmpeg
# can change the sound of an edit, so only the fixes of ours count; the others keep their output.
LIBRARIES = {
    "ffmpeg": ("https://git.ffmpeg.org/ffmpeg.git", 2),
    "libogg": ("https://github.com/xiph/ogg.git", 0),
    "libvorbis": ("https://github.com/xiph/vorbis.git", 0),
    "libopus": ("https://github.com/xiph/opus.git", 0),
}
Version = tuple[int, ...]


def pinned(lock: str) -> dict[str, str]:
    """Name and version of every library in the text of sources.lock."""
    return {name: version for name, version, *_rest in map(str.split, lock.splitlines()) if name != "#"}


def versions(tags: str) -> set[Version]:
    """The released versions in what ``git ls-remote --tags`` says: v1.3.7, n8.1.4; no betas and no candidates."""
    return {tuple(map(int, found.split("."))) for found in re.findall(r"refs/tags/[vn]?(\d+(?:\.\d+)+)$", tags, re.M)}


def newer(version: str, released: set[Version], keep: int) -> str | None:
    """The newest release after ``version`` with the same first ``keep`` numbers."""
    ours = tuple(map(int, version.split(".")))
    later = [each for each in released if each > ours and each[:keep] == ours[:keep]]
    return ".".join(map(str, max(later))) if later else None


def check() -> list[str]:
    """One line for each library that is behind."""
    have = pinned(SOURCES.read_text(encoding="utf-8"))
    behind = []
    for name, (address, keep) in LIBRARIES.items():
        command = ["git", "ls-remote", "--tags", "--refs", address]
        tags = subprocess.run(command, check=True, capture_output=True, text=True, timeout=60).stdout  # nosec B603
        released = versions(tags)
        if not released:
            raise RuntimeError(f"{address} names no versions any more: look there")
        found = newer(have[name], released, keep)
        print(f"{name} {have[name]}: {f'{found} is out' if found else 'the newest'}")
        if found:
            behind.append(f"{name}: {have[name]} is pinned, {found} is out")
    return behind
