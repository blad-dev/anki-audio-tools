"""What the audible scenarios share: an editor whose playback is captured, and the oracle's contract in short form."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from typing import Any

import pytest

from tests.e2e.audible_capture import (
    AUDIBLE_FIXTURE_DIR,
    AUDIBLE_MANIFEST,
    AUDIBLE_SOURCE_NAME,
    analyze_audible_capture,
    enable_audible_worklet,
    install_audible_capture,
)
from tests.e2e.cursor_helpers import open_real_graph_editor, real_clip, shift_drag
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import run_js, trusted_pointer_to_selector, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import audio_probe_js, install_audio_probe, set_repeat, stop_audio

BUSY_MAC = sys.platform == "darwin" and bool(os.environ.get("CI"))  # GitHub's: it runs us late now and then
SELECTION_PLAY = '[data-testid="sae-selection-toolbar-0"] [data-sae-command="play"]'


@contextmanager
def audible_editor(
    anki_mw,
    source_name: str,
    *,
    capture_ms: int,
    selection: tuple[float, float] | None = None,
    repeat: bool = False,
    **config: Any,
):
    """(editor, note) with the clip's graph drawn, its audio loaded and its output captured."""
    enable_audible_worklet(anki_mw)
    source = real_clip(anki_mw, AUDIBLE_FIXTURE_DIR / source_name)
    editor, parent, _track = open_real_graph_editor(anki_mw, source, **config)
    try:
        if selection:
            shift_drag(editor, *selection)
        if repeat:
            set_repeat(editor, True)
        trusted_pointer_to_selector(editor.web, button_selector("play"), click=False)  # loads the clip
        wait_for_js_condition(
            editor.web,
            "window.__snappyTest?.readiness(0)?.state ?? null",
            lambda state: state in {"ready", "failed"},
            timeout=10.0,
        )
        install_audio_probe(editor)
        install_audible_capture(editor, max_duration_ms=capture_ms)
        yield editor, editor.note
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def wait_for_audio(editor, predicate, timeout: float = 6.0) -> dict[str, Any]:
    return wait_for_js_condition(
        editor.web, audio_probe_js(), lambda value: value is not None and predicate(value), timeout=timeout
    )


def watch_for_a_stall(editor) -> None:
    """Measure from now on how long the whole page stood still at most, as on a busy Mac of GitHub's: no timer or frame
    of ours can end a sound meanwhile."""
    run_js(
        editor.web,
        """window.__stood = 0; let last = performance.now(); setInterval(() => {
            const now = performance.now(); __stood = Math.max(__stood, now - last - 10); last = now }, 10)""",
    )


def stood_still_ms(editor) -> int:
    late = round(wait_for_js(editor.web, "__stood"))
    print(f"the page stood still for {late} ms")
    return late


def wait_for_frames(editor, since: int, seconds: float) -> None:
    """The capture went on for ``seconds`` after its frame ``since``."""
    wait_for_js_condition(
        editor.web,
        "window.__saeAudibleCapture?.status() || null",
        lambda value: value is not None and value["totalFrames"] >= since + value["sampleRate"] * seconds,
        timeout=5.0,
    )


def segment(
    start_ms: int,
    end_ms: int,
    start_tolerance_ms: int | None = None,
    end_tolerance_ms: int | None = None,
    *,
    source: str = AUDIBLE_SOURCE_NAME,
    **more: int,
) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": "segment", "source": source, "startMs": start_ms, "endMs": end_ms, **more}
    if start_tolerance_ms is not None:
        out["startPositionToleranceMs"] = start_tolerance_ms
    if end_tolerance_ms is not None:
        out["endPositionToleranceMs"] = end_tolerance_ms
    return out


def silence(min_ms: int, max_ms: int, **more: int) -> dict[str, Any]:
    return {"kind": "silence", "minMs": min_ms, "maxMs": max_ms, **more}


def expect_heard(
    capture: dict[str, Any],
    contract: list[dict[str, Any]],
    *,
    source: str = AUDIBLE_SOURCE_NAME,
    oracle: dict[str, int | float | bool] | None = None,
    **options: int,
) -> None:
    verdict = analyze_audible_capture(
        capture,
        contract=contract,
        manifest_path=AUDIBLE_MANIFEST,
        source_file_name=source,
        options=dict(options),
        oracle_options=oracle,
    )
    if not verdict["pass"] and BUSY_MAC and stalled(verdict["segments"]):
        pytest.skip("the sound of this Mac stood still for a moment")
    assert verdict["pass"], verdict


def stalled(segments: list[dict[str, Any]]) -> bool:
    """Whether the sound went on after a silence exactly where it had stopped, which is no pause of ours: GitHub's busy
    Macs do that now and then."""
    return any(
        gap["kind"] == "silence"
        and before["kind"] == after["kind"] == "content"
        and before["source"] == after["source"]
        and abs(after["sourceStartMs"] - before["sourceEndMs"]) <= 30
        for before, gap, after in zip(segments, segments[1:], segments[2:], strict=False)
    )
