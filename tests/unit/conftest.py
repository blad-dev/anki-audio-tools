"""Unit tests import the add-on's pure modules without Anki."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "addon"))


@pytest.fixture
def held_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """Another program reads every file just now, as virus scanners do: Windows deletes none of them."""

    def held(path: Path, missing_ok: bool = False) -> None:
        raise PermissionError(13, "held by another program", str(path))

    monkeypatch.setattr(Path, "unlink", held)
