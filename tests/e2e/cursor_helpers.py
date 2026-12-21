"""Helpers of the cursor, selection and region playback scenarios (F-GRA-05, F-GRA-06, F-PLY-02, F-PLY-04).

They use real recordings: the clips of ``tests/e2e/fixtures/audio`` (``forvo_Vertrag.ogg``: a German word, 2.4 s)
and an MP3 made from it. Pointer gestures are dispatched as the page's own pointer events, with the plot's
position read from the graph, so the clientX a test uses is what a mouse at that place gives.
"""

from __future__ import annotations

import json
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "audio"
SPEECH = FIXTURES / "forvo_Vertrag.ogg"
TOLERANCE_MS = 75  # the original's tolerance for cursor and seek


def real_clip(anki_mw, fixture: Path = SPEECH, name: str | None = None) -> Path:
    """The recording copied into the collection's media folder."""
    target = Path(anki_mw.col.media.dir()) / (name or fixture.name)
    shutil.copy2(fixture, target)
    return target


def real_mp3(anki_mw, name: str = "editor_real_speech.mp3") -> Path:
    """The speech clip as an MP3 (a different decoder path in the webview than Ogg)."""
    target = Path(anki_mw.col.media.dir()) / name
    subprocess.run(  # nosec B603
        [
            str(ffmpeg_tool("ffmpeg")),
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(SPEECH),
            "-b:a",
            "192k",
            str(target),
        ],
        check=True,
        capture_output=True,
    )
    return target


def open_real_graph_editor(anki_mw, source: Path, **config: object):
    """An editor on a note with ``source`` and its graph drawn: (editor, parent, track)."""
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False, **config)
    editor, parent = open_editor(anki_mw, note)
    track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
    return editor, parent, track


def pointer(editor, kind: str, ratio: float, *, shift: bool = False, target: str = "plot", ord_: int = 0) -> None:
    """One pointer event at ``ratio`` along the plot's drawn width; ``kind`` is down, move or up."""
    run_js(
        editor.web,
        f"""
        (() => {{
          const graph = window.__snappyTest.graph({ord_});
          const node = {json.dumps(target)} === "plot"
            ? document.querySelector('[data-testid="sae-graph-plot-{ord_}"]')
            : document.querySelector({json.dumps(target)});
          const box = node.getBoundingClientRect();
          const x = graph.plot.left + graph.plot.width * {ratio};
          const init = {{
            clientX: x, clientY: box.top + 60, bubbles: true, shiftKey: {json.dumps(shift)}, button: 0,
            buttons: {1 if kind != "up" else 0}, pointerId: 1,
          }};
          const down = {json.dumps(kind)} === "down";
          (down ? node : window).dispatchEvent(new PointerEvent("pointer{kind}", init));
        }})()
        """,
    )


def drag_cursor(editor, ratio: float, ord_: int = 0) -> None:
    """A click-and-release on the plot at ``ratio``: the cursor goes there."""
    pointer(editor, "down", ratio, ord_=ord_)
    pointer(editor, "up", ratio, ord_=ord_)


def graph_state(editor, ord_: int = 0) -> dict[str, Any]:
    return wait_for_js_condition(editor.web, f"window.__snappyTest.graph({ord_})", lambda s: s is not None)


def wait_for_graph(editor, predicate, ord_: int = 0, timeout: float = 5.0) -> dict[str, Any]:
    return wait_for_js_condition(
        editor.web, f"window.__snappyTest.graph({ord_})", lambda s: s is not None and predicate(s), timeout=timeout
    )


def audio_ms_js(ord_: int = 0) -> str:
    return f"Math.round((window.__snappyTest.audio({ord_})?.currentTime ?? -1) * 1000)"


def selection_pointer(editor, kind: str, ratio: float, edge: str | None = None, ord_: int = 0, *, shift: bool = False):
    """A pointer event on the plot, or on the selection's ``edge`` handle for a ``down``."""
    target = f'[data-testid="sae-selection-resize-{edge}-{ord_}"]' if edge and kind == "down" else "plot"
    pointer(editor, kind, ratio, shift=shift, target=target, ord_=ord_)


def shift_drag(editor, start: float, end: float, ord_: int = 0) -> None:
    """A Shift-drag along the plot from ``start`` to ``end`` (ratios of its drawn width)."""
    pointer(editor, "down", start, shift=True, ord_=ord_)
    pointer(editor, "move", end, shift=True, ord_=ord_)
    pointer(editor, "up", end, shift=True, ord_=ord_)


def shift_click(editor, ratio: float, ord_: int = 0) -> None:
    pointer(editor, "down", ratio, shift=True, ord_=ord_)
    pointer(editor, "up", ratio, shift=True, ord_=ord_)


def plain_drag(editor, start: float, end: float, ord_: int = 0) -> None:
    pointer(editor, "down", start, ord_=ord_)
    pointer(editor, "move", end, ord_=ord_)
    pointer(editor, "up", end, ord_=ord_)


def drag_handle(editor, edge: str, start: float, end: float, ord_: int = 0) -> None:
    selection_pointer(editor, "down", start, edge, ord_)
    pointer(editor, "move", end, ord_=ord_)
    pointer(editor, "up", end, ord_=ord_)


def is_range(value, start_ms: float, end_ms: float, tolerance: float = 2) -> bool:
    """``value`` is a {startMs, endMs} within ``tolerance`` ms of the two times."""
    return (
        value is not None
        and abs(value["startMs"] - start_ms) <= tolerance
        and abs(value["endMs"] - end_ms) <= tolerance
    )
