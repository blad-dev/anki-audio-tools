from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from typing import Any

import pytest

from tests.corpus.build import build
from tests.diff import original as original_code

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "addon"))
EXE = ".exe" if sys.platform == "win32" else ""


def tool(name: str) -> Path:
    """Our build of FFmpeg 8.1.4's command line, which has what the original's had."""
    found = sorted((ROOT / "engine" / "third_party" / "build").glob(f"*/prefix/bin/{name}{EXE}"))
    assert found, "run scripts/dev.py build-ffmpeg"
    return found[0]


class Engine:
    """The release engine over stdio, asked from any thread."""

    def __init__(self) -> None:
        binary = ROOT / "engine" / "target" / "release" / f"snappy-engine{EXE}"
        workers = str(os.cpu_count() or 2)
        self._process = subprocess.Popen(
            [str(binary)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "SNAPPY_BACKGROUND_WORKERS": workers},
            text=True,
            encoding="utf-8",
        )
        self._ids = itertools.count(1)
        self._answers: dict[int, Queue[dict[str, Any]]] = {}
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self._process.stdout
        for line in self._process.stdout:
            message = json.loads(line)
            if "ok" in message or "error" in message:
                self._answers.pop(message["id"]).put(message)

    def ask(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        answer: Queue[dict[str, Any]] = Queue()
        with self._lock:
            request = next(self._ids)
            self._answers[request] = answer
            assert self._process.stdin
            message = {"id": request, "method": method, "params": params, "lane": "background"}
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        return answer.get(timeout=600)

    def stop(self) -> None:
        self._process.kill()
        self._process.wait()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    engine = Engine()
    yield engine
    engine.stop()


@pytest.fixture(scope="session")
def original() -> Iterator[Any]:
    with tempfile.TemporaryDirectory(prefix="snappy-diff-") as folder:
        yield original_code.load(Path(folder))


@pytest.fixture(scope="session")
def corpus() -> Iterator[dict[str, Path]]:
    with tempfile.TemporaryDirectory(prefix="snappy-diff-") as folder:
        yield build(Path(folder), tool("ffmpeg"))


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """For the files of one test, the original's own temporary ones too. pytest would keep them: gigabytes."""
    with tempfile.TemporaryDirectory(prefix="snappy-diff-") as folder:
        monkeypatch.setattr(tempfile, "tempdir", folder)
        yield Path(folder)
