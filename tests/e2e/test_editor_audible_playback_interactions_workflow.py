"""What is heard when a repeat is interrupted (F-PLY-01, F-PLY-04).

Ported from the original's e2e/test_editor_audible_playback_interactions_workflow.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.audible_capture import AUDIBLE_SOURCE_NAME, finish_audible_capture
from tests.e2e.audible_scenarios import (
    SELECTION_PLAY,
    audible_editor,
    audio_probe_js,
    expect_heard,
    segment,
    silence,
    wait_for_audio,
)
from tests.e2e.cursor_helpers import shift_drag
from tests.e2e.editor_helpers import button_selector, wait_for_generated_file
from tests.e2e.helpers import click_selector, run_js, wait_for_js
from tests.e2e.playback_helpers import set_repeat, stop_audio, trusted_click

pytestmark = [pytest.mark.shared_desktop]


def test_audible_replacing_selection_during_repeat_cancels_the_old_region(anki_mw) -> None:
    """Neither a pass nor a timer of the old selection survives its replacement."""
    with audible_editor(
        anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=3000, selection=(0.2, 0.3), repeat=True, repeat_pause_seconds=0.15
    ) as (editor, _note):
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["currentTimeMs"] >= 2500)
        # A slow computer's page gets the drag late: the old sound has to end where it was let go, not where we asked.
        run_js(
            editor.web,
            f"addEventListener('pointerup', () => {{ window.__dropped = {audio_probe_js()} }},"
            " { capture: true, once: true })",
        )
        shift_drag(editor, 0.6, 0.7)
        wait_for_audio(editor, lambda value: value["playCalls"] == 2 and value["currentTimeMs"] >= 6400)
        dropped = round(wait_for_js(editor.web, "__dropped")["currentTimeMs"])
        print(f"the drag ended at {dropped} ms")
        assert 2500 <= dropped < 2950  # still in the old selection
        set_repeat(editor, False)
        wait_for_audio(editor, lambda value: value["playCalls"] == 2 and value["state"]["state"] == "stopped")
        expect_heard(
            finish_audible_capture(editor),
            # The old pass is stopped before the new one starts: a slow machine can hear a gap between them.
            [segment(2000, dropped, 80, 130), silence(0, 40), segment(6000, 7000, 90, 130)],
            durationToleranceMs=190,
            maxTransitionMs=250,
            sourcePositionToleranceMs=80,
        )


def test_audible_selection_ends_where_it_should_in_a_hidden_window(anki_mw) -> None:
    """No frames are drawn there, and the page hears of the clip's position only every 250 ms."""
    with audible_editor(anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=3000, selection=(0.2, 0.26)) as (editor, _note):
        run_js(editor.web, "window.requestAnimationFrame = () => 1")
        # No timer of ours can end the sound while the whole page stands still, as on a busy Mac of GitHub's (115 ms).
        run_js(
            editor.web,
            """window.__stood = 0; let last = performance.now(); setInterval(() => {
                const now = performance.now(); __stood = Math.max(__stood, now - last - 10); last = now }, 10)""",
        )
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["playCalls"] == 1 and value["state"]["state"] == "stopped")
        late = 80 + round(wait_for_js(editor.web, "__stood"))
        print(f"end may be {late} ms late")
        expect_heard(
            finish_audible_capture(editor),
            [segment(2000, 2600, 80, late)],
            durationToleranceMs=late,
            maxTransitionMs=250,
        )


def test_audible_transform_during_repeat_stops_old_audio_and_autoplays_new_source(anki_mw) -> None:
    """An edit silences the old file at once, and the new file plays from its start."""
    with audible_editor(
        anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=5000, selection=(0.2, 0.3), repeat=True, repeat_pause_seconds=0.15
    ) as (editor, note):
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["currentTimeMs"] >= 2400)
        click_selector(editor.web, button_selector("volume-down"), timeout=5.0)
        generated = wait_for_generated_file(note, Path(anki_mw.col.media.dir()), AUDIBLE_SOURCE_NAME)
        wait_for_audio(
            editor,
            lambda value: (
                value["state"]["src"] == generated
                and value["state"]["state"] == "playing"
                and value["currentTimeMs"] >= 350
            ),
            timeout=12.0,
        )
        set_repeat(editor, False)
        stop_audio(editor)
        expect_heard(
            finish_audible_capture(editor),
            [
                segment(2000, 2400, 80, 700, minDurationMs=250, maxDurationMs=1100),
                silence(10, 3500),  # the original's edits took 100 ms or more; these take a few tens (P3)
                segment(0, 500, 90, 350, minDurationMs=250, maxDurationMs=1200),
            ],
            oracle={"transitionMaxMs": 40},
            durationToleranceMs=190,
            maxTransitionMs=250,
            sourcePositionToleranceMs=80,
        )
