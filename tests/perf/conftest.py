"""Perf harness in real Anki (SPEC §4). Reuses the e2e fixtures and reports every limit.

`scripts/dev.py perf [--slack N]` runs it. Each test records its numbers before it asserts,
so the summary shows every measured limit, also when one fails.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.e2e.conftest import *  # noqa: F403 - the e2e fixtures and hooks
from tests.e2e.conftest import (  # * leaves names with _ out; without these a modal window waits for a click forever
    ROOT,
    _fail_on_unexpected_error_channels,  # noqa: F401
    _guard_unfaked_native_playback,  # noqa: F401
    _no_modal_dialogs,  # noqa: F401
)

SLACK = float(os.environ.get("SNAPPY_PERF_SLACK", "1"))
# P9 needs exact JS heap numbers and a forced collection before each sample. Anki sets no
# Chromium flags of its own with its default (OpenGL) driver, so this adds and removes nothing.
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(
    filter(None, [os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS"), "--enable-precise-memory-info --js-flags=--expose-gc"])
)
RESULTS: list[dict[str, object]] = []


def record(limit_id: str, what: str, value: float, limit: float, unit: str = "ms") -> bool:
    """Remember one measurement; True when it holds (with the slack for slow computers, but not for file sizes)."""
    holds = value <= limit * (1 if unit == "KB" else SLACK)
    RESULTS.append(
        {"id": limit_id, "what": what, "value": round(value, 3), "limit": limit, "unit": unit, "holds": holds}
    )
    return holds


def check(*limit_ids: str) -> None:
    failed = [row for row in RESULTS if row["id"] in limit_ids and not row["holds"]]
    assert not failed, "limits not met: " + "; ".join(
        f"{row['id']} {row['what']}: {row['value']} {row['unit']} > {row['limit']}" for row in failed
    )


@pytest.fixture(scope="session", autouse=True)
def _write_results():
    yield
    out = ROOT / "e2e-artifacts" / "perf.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"slack": SLACK, "results": RESULTS}, indent=1), encoding="utf-8")


def pytest_terminal_summary(terminalreporter) -> None:
    if not RESULTS:
        return
    terminalreporter.section(f"speed limits (slack {SLACK:g})")
    for row in RESULTS:
        mark = "ok  " if row["holds"] else "FAIL"
        terminalreporter.write_line(
            f"{mark} {row['id']:<4} {row['what']:<58} {row['value']:>10} {row['unit']:<3} ≤ {row['limit']}"
        )
    terminalreporter.write_line(f"written to {Path('e2e-artifacts') / 'perf.json'}")
