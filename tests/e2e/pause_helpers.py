"""The folders Shorten Pauses keeps (F-OPS-11), for the scenarios."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID


def runs_of(source: Path) -> set[Path]:
    root = sys.modules[f"{ADDON_NUMERIC_ID}.runtime"].artifact_root()
    return set(root.glob(f"{source.stem}__*")) if root.exists() else set()


def remove_runs_of(source: Path) -> None:
    for run in runs_of(source):
        shutil.rmtree(run)
