"""Real-webview playback checked on the PCM it really emits (F-PLY-01, F-PLY-04).

Ported from the original's e2e/test_editor_audible_playback_workflow.py. The m4a recovery scenario starts its silent
capture with a click on the Play menu, as the original did.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.audible_capture import (
    AUDIBLE_SOURCE_NAME,
    audible_capture_status,
    finish_audible_capture,
    install_audible_capture,
)
from tests.e2e.audible_scenarios import (
    BUSY_MAC,
    SELECTION_PLAY,
    audible_editor,
    expect_heard,
    segment,
    silence,
    stood_still_ms,
    wait_for_audio,
    wait_for_frames,
    watch_for_a_stall,
)
from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.cursor_helpers import drag_cursor, wait_for_graph
from tests.e2e.editor_helpers import button_selector, sound_filename, status_js, wait_for_generated_file
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import set_repeat, stop_audio, trusted_click

pytestmark = [pytest.mark.shared_desktop]
M4A = "addressable-timecode.m4a"
CONVERT = '[data-testid="sae-convert-to-mp3-0"]'


def test_audible_wav_playback_emits_the_requested_source_prefix(anki_mw) -> None:
    """Real browser playback emits addressable, non-silent PCM from the start of the file."""
    with audible_editor(anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=1200) as (editor, _note):
        trusted_click(editor, button_selector("play"))
        wait_for_audio(editor, lambda value: value["currentTimeMs"] >= 600)
        stop_audio(editor)  # on a slow machine this comes late
        paused = wait_for_audio(editor, lambda value: value["paused"])["currentTimeMs"]
        capture = finish_audible_capture(editor)
        health = {key: value for key, value in capture.items() if key != "samples"}
        assert capture["totalFrames"] >= capture["sampleRate"] * 0.45, health
        expect_heard(capture, [segment(0, round(paused), 55, 140)], durationToleranceMs=140, maxLeadingSilenceMs=250)


@pytest.mark.parametrize("extension", ["wav", "mp3", "ogg"])
def test_audible_selected_playback_emits_only_the_selected_region(anki_mw, extension: str) -> None:
    """No wrong start, and no sound from beyond the selection's end."""
    source = f"addressable-timecode.{extension}"
    with audible_editor(anki_mw, source, capture_ms=1800, selection=(0.2, 0.3)) as (editor, _note):
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["playCalls"] == 1 and value["currentTimeMs"] > 2000)
        wait_for_audio(editor, lambda value: value["playCalls"] == 1 and value["state"]["state"] == "stopped")
        expect_heard(
            finish_audible_capture(editor),
            [segment(2000, 3000, 70, 90, source=source)],
            source=source,
            durationToleranceMs=100,
            maxLeadingSilenceMs=250,
        )


def test_audible_selected_repeat_has_bounded_passes_gap_and_terminal_silence(anki_mw) -> None:
    """Each pass starts at the selection, and no timer is left once Repeat is off."""
    with audible_editor(
        anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=3400, selection=(0.4, 0.5), repeat=True, repeat_pause_seconds=0.2
    ) as (editor, _note):
        watch_for_a_stall(editor)
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["playCalls"] == 2 and value["currentTimeMs"] >= 4300)
        set_repeat(editor, False)
        wait_for_audio(editor, lambda value: value["playCalls"] == 2 and value["state"]["state"] == "stopped")
        starts, stood = 100 if BUSY_MAC else 70, stood_still_ms(editor)
        once = segment(4000, 5000, None, starts + stood)
        expect_heard(
            finish_audible_capture(editor),
            [once, silence(120, 320 + stood, expectedMs=200), once],
            durationToleranceMs=110 + stood,
            maxLeadingSilenceMs=250,
            sourcePositionToleranceMs=starts,
        )


def test_audible_unsupported_m4a_recovery_converts_plays_and_preserves_history(anki_mw) -> None:
    """A refused m4a is silent; "Convert to MP3" plays the MP3, keeps the settings and can be undone."""
    with audible_editor(anki_mw, M4A, capture_ms=4000, output_format="flac") as (editor, note):
        toggle = '.sae-controls[data-sae-ord="0"] [data-sae-menu="play"]'
        trusted_click(editor, toggle)
        wait_for_frames(editor, 0, 0.5)
        click_selector(editor.web, toggle, timeout=5.0)
        click_selector(editor.web, button_selector("play"), timeout=5.0)
        refused = wait_for_js_condition(editor.web, status_js(), lambda text: "AQE-PLAYBACK-002" in str(text), 5.0)
        assert "AQE-MEDIA-002" not in refused
        assert sound_filename(note.fields[0]) == M4A
        expect_heard(finish_audible_capture(editor), [silence(450, 3000)], source=M4A)

        media_dir = Path(anki_mw.col.media.dir())
        click_selector(editor.web, CONVERT, timeout=5.0)
        generated = wait_for_generated_file(note, media_dir, M4A)
        assert generated.endswith(".mp3")
        wait_for_audio(
            editor, lambda value: value["state"]["src"] == generated and value["currentTimeMs"] >= 700, timeout=8.0
        )
        trusted_click(editor, button_selector("play"))
        wait_for_audio(editor, lambda value: value["state"]["state"] == "paused")
        wait_for_graph(editor, lambda state: state["hasTrack"] and state["sourceFilename"] == generated, timeout=10.0)
        drag_cursor(editor, 0.0)
        wait_for_graph(editor, lambda state: state["cursorMs"] <= 80)

        install_audible_capture(editor, max_duration_ms=1600)
        click_selector(editor.web, button_selector("play"), timeout=5.0)
        wait_for_audio(
            editor, lambda value: value["state"]["state"] == "playing" and 700 <= value["currentTimeMs"] < 1500
        )
        before_stop = audible_capture_status(editor)["totalFrames"]
        trusted_click(editor, button_selector("play"))  # on a slow machine this comes late
        paused = wait_for_audio(editor, lambda value: value["state"]["state"] == "paused")["currentTimeMs"]
        wait_for_frames(editor, before_stop, 0.12)
        capture = finish_audible_capture(editor)
        assert capture["error"] is None
        assert capture["totalFrames"] < capture["maxFrames"]
        expect_heard(
            capture,
            [segment(0, round(paused), 120, 170, source=M4A)],
            source=M4A,
            # The capture often begins some 10 ms before the sound. The oracle's first windows are part silence then,
            # and it guesses where they come from: up to 30 ms, more than the 20 ms it takes for a transition by itself.
            oracle={"transitionMaxMs": 40},
            durationToleranceMs=180,
            maxLeadingSilenceMs=250,
            maxTransitionMs=40,
            sourcePositionToleranceMs=80,
        )
        assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["output_format"] == "flac"

        trusted_click(editor, button_selector("undo"))
        wait_for_condition(lambda: sound_filename(note.fields[0]) == M4A, timeout=10.0, message="undo")
        # The restored file starts by itself and is refused; a click before that would only pause it.
        wait_for_audio(editor, lambda value: value["state"]["src"] == M4A and value["state"]["state"] == "stopped")
        trusted_click(editor, button_selector("play"))
        wait_for_js_condition(editor.web, f"!!document.querySelector('{CONVERT}')", lambda shown: shown is True, 8.0)
        trusted_click(editor, button_selector("redo"))
        wait_for_condition(lambda: sound_filename(note.fields[0]) == generated, timeout=10.0, message="redo")
        wait_for_audio(editor, lambda value: value["state"]["src"] == generated and value["currentTimeMs"] > 0)


def test_audible_pause_reposition_resume_emits_silence_then_new_cursor(anki_mw) -> None:
    """Moving the cursor while paused is silent, and Play goes on from there."""
    with audible_editor(anki_mw, AUDIBLE_SOURCE_NAME, capture_ms=5000, selection=(0.2, 0.5)) as (editor, _note):
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["currentTimeMs"] >= 2500)
        trusted_click(editor, SELECTION_PLAY)  # on a slow machine this comes late
        paused = wait_for_audio(editor, lambda value: value["state"]["state"] == "paused")["currentTimeMs"]
        drag_cursor(editor, 0.4)
        wait_for_frames(editor, audible_capture_status(editor)["totalFrames"], 0.2)
        trusted_click(editor, SELECTION_PLAY)
        wait_for_audio(editor, lambda value: value["playCalls"] == 2 and value["currentTimeMs"] >= 4400)
        stop_audio(editor)  # late, too
        stopped = wait_for_audio(editor, lambda value: value["state"]["state"] == "paused")["currentTimeMs"]
        expect_heard(
            finish_audible_capture(editor),
            [segment(2000, round(paused), 80, 160), silence(150, 800), segment(4000, round(stopped), 90, 160)],
            oracle={"transitionMaxMs": 40},  # the end, as an Intel Mac heard it: 30 ms that were part silence
            maxTransitionMs=40,
            durationToleranceMs=170,
            sourcePositionToleranceMs=80,
        )
