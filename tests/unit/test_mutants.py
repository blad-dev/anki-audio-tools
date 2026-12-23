"""The mutation tests' lists follow the code (the run itself is weekly and takes long)."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import mutants


@pytest.mark.parametrize("file", mutants.UI)
def test_every_listed_function_of_the_ui_exists(file: str) -> None:
    functions = mutants.UI[file]
    assert len(mutants.lines_of(mutants.ROOT / "ui" / "src" / file, functions)) == len(functions)


def test_every_listed_python_module_exists() -> None:
    config = tomllib.loads((mutants.CONFIG / "mutmut.toml").read_text(encoding="utf-8"))
    listed = config["tool"]["mutmut"]["only_mutate"]
    assert [path for path in listed if not (mutants.ROOT / "addon" / path).is_file()] == []


def test_explained_survivors_are_in_files_that_are_mutated() -> None:
    explained = tomllib.loads(mutants.EXPLAINED.read_text(encoding="utf-8"))["ui"]
    assert {entry["where"] for entry in explained} <= mutants.UI.keys()
