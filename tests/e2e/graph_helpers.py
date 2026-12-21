"""Graph helpers for E2E tests (ported from the original's editor_graph_helpers.py).

The original drew an SVG and read its paths from the DOM; v2 draws on a Canvas, so the page's test API reports
what it drew: ``__snappyTest.graph(ord)``.
"""

from __future__ import annotations

import subprocess  # nosec B404
from pathlib import Path
from typing import Any

from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import click_selector, wait_for_js_condition


def graph_js(ord_: int = 0) -> str:
    return f"window.__snappyTest?.graph({ord_}) ?? null"


def wait_for_graph_state(editor, predicate, ord_: int = 0, timeout: float = 10.0) -> dict[str, Any]:
    return wait_for_js_condition(
        editor.web, graph_js(ord_), lambda state: state is not None and predicate(state), timeout=timeout
    )


def wait_for_track(editor, predicate=lambda state: True, ord_: int = 0, timeout: float = 30.0) -> dict[str, Any]:
    """A drawn graph with the toolbar usable again, as the original's _wait_for_visualizer_track."""
    return wait_for_graph_state(
        editor,
        lambda state: (
            state["hasTrack"] and state["durationMs"] > 0 and not state["allButtonsDisabled"] and predicate(state)
        ),
        ord_,
        timeout,
    )


def click_graph_and_wait(editor, predicate=lambda state: True, ord_: int = 0, timeout: float = 30.0) -> dict[str, Any]:
    click_selector(editor.web, button_selector("graph", ord_), timeout=5.0)
    wait_for_graph_state(editor, lambda state: state["active"], ord_, timeout=5.0)
    return wait_for_track(editor, predicate, ord_, timeout)


def lavfi_audio(path: Path, graph: str, *extra: str) -> None:
    """An audio fixture from an FFmpeg filter graph, made with the ffmpeg built from the engine's FFmpeg."""
    from tests.e2e.conftest import ffmpeg_tool

    subprocess.run(  # nosec B603
        [
            str(ffmpeg_tool("ffmpeg")),
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-filter_complex",
            graph,
            *extra,
            str(path),
        ],
        check=True,
        capture_output=True,
    )
