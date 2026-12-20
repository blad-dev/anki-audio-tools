"""contracts/codegen.py: shared definitions live once, in common.schema.json, and reach every language."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("codegen", ROOT / "contracts" / "codegen.py")
assert _spec and _spec.loader
codegen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codegen)


def _schema(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "contracts" / f"{name}.schema.json").read_text(encoding="utf-8"))


def _python_constants() -> dict[str, Any]:
    namespace: dict[str, Any] = {}
    exec(codegen.python_source(), namespace)
    return namespace


def test_a_definition_in_two_schemas_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    same = {"type": "string", "enum": ["a"]}
    schemas = {"common": {"$defs": {}}, "engine": {"$defs": {"X": same}}, "bridge": {"$defs": {"X": same}}}
    monkeypatch.setattr(codegen, "_load", lambda name: schemas[name])
    with pytest.raises(SystemExit, match=r"common\.schema\.json"):
        codegen.python_source()


def test_engine_and_bridge_define_nothing_common_defines() -> None:
    common = set(_schema("common")["$defs"])
    assert "SizeReductionMode" in common
    for name in ("engine", "bridge"):
        assert not common & set(_schema(name)["$defs"]), name


def test_compress_levels_and_limits_come_from_the_schema() -> None:
    defs = _schema("common")["$defs"]
    levels = defs["SizeReductionMode"]["x-levels"]
    assert list(levels) == defs["SizeReductionMode"]["enum"]
    constants = _python_constants()
    assert constants["SIZE_REDUCTION_LEVELS"] == levels
    assert constants["SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES"] == tuple(defs["SizeReductionSampleRateHz"]["enum"])
    assert constants["SIZE_REDUCTION_BITRATE_KBPS_RANGE"] == (16, 320)
    assert constants["SIZE_REDUCTION_CHANNELS_RANGE"] == (1, 2)


def test_rust_gets_the_level_table() -> None:
    rust = codegen.rust_source()
    assert "impl SizeReductionMode {" in rust
    normal = rust.split("SizeReductionMode::Normal => SizeReductionLevel {", 1)[1].split("},", 1)[0]
    level = _schema("common")["$defs"]["SizeReductionMode"]["x-levels"]["normal"]
    for key, value in level.items():
        assert f"{key}: {value}," in normal
    assert "pub const SIZE_REDUCTION_BITRATE_KBPS_RANGE: (u32, u32) = (16, 320);" in rust


def test_typescript_gets_the_same_constants() -> None:
    ts = codegen.typescript_source()
    assert "export const SIZE_REDUCTION_LEVELS = {" in ts
    assert "export const SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES = [8000," in ts
    assert "export const SIZE_REDUCTION_BITRATE_KBPS_RANGE = [16, 320] as const;" in ts
