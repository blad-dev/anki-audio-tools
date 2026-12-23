"""The weekly look for newer releases of the engine's C libraries."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import outdated

TAGS = """\
aaaa\trefs/tags/n8.1
aaaa\trefs/tags/n8.1.4
aaaa\trefs/tags/n8.1.10
aaaa\trefs/tags/n9.1
aaaa\trefs/tags/n9.2-dev
aaaa\trefs/tags/v1.6.1-rc1
"""


def test_every_library_it_looks_for_is_pinned() -> None:
    have = outdated.pinned(outdated.SOURCES.read_text(encoding="utf-8"))
    assert outdated.LIBRARIES.keys() <= have.keys()
    assert "#" not in have


def test_only_finished_releases_count() -> None:
    assert outdated.versions(TAGS) == {(8, 1), (8, 1, 4), (8, 1, 10), (9, 1)}


@pytest.mark.parametrize(
    ("version", "keep", "found"),
    [("8.1.4", 2, "8.1.10"), ("8.1.10", 2, None), ("8.1.10", 0, "9.1"), ("9.1", 0, None), ("7.0", 1, None)],
)
def test_the_newest_release_of_the_same_series(version: str, keep: int, found: str | None) -> None:
    assert outdated.newer(version, outdated.versions(TAGS), keep) == found
