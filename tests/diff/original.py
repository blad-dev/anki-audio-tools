"""The original add-on's own processing code, from its last commit in this repository, without Anki."""

from __future__ import annotations

import importlib
import io
import subprocess
import sys
import tarfile
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "ba15efc64cf745df95a95b863de5eb9d4345708b"  # `main` when v2 was written
PACKAGE = "anki_audio_quick_editor"


def load(folder: Path) -> types.SimpleNamespace:
    """Its modules that process audio, unpacked into ``folder``."""
    git = ["git", "-C", str(ROOT)]
    if subprocess.run([*git, "cat-file", "-e", COMMIT], capture_output=True, check=False).returncode:
        subprocess.run([*git, "fetch", "-q", "--depth=1", "origin", COMMIT], check=True)
    packed = subprocess.run([*git, "archive", COMMIT, f"addon/{PACKAGE}"], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
        archive.extractall(folder, filter="data")
    package: Any = types.ModuleType(PACKAGE)  # its own __init__ needs Anki
    package.__path__ = [str(folder / "addon" / PACKAGE)]
    sys.modules[PACKAGE] = package

    def module(name: str) -> types.ModuleType:
        return importlib.import_module(f"{PACKAGE}.{name}")

    return types.SimpleNamespace(
        processor=module("audio_processor"),
        rendering=module("audio_rendering"),
        hum=module("audio_pitch_hum"),
        state=module("audio_state"),
        prosody=module("prosody_praat"),
        errors=module("errors"),
    )
