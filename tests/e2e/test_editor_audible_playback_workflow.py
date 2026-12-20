"""Real-webview playback checked on the PCM it really emits (F-PLY-01).

Ported from the original's e2e/test_editor_audible_playback_workflow.py. The selected-region, cursor and m4a
recovery scenarios wait for M2. The original opened the graph first, which loaded the clip; this port loads
it as a pointer over Play does. The graph step comes back in M2.
"""

from __future__ import annotations

import pytest

from tests.e2e.audible_capture import (
    AUDIBLE_FIXTURE_DIR,
    AUDIBLE_MANIFEST,
    AUDIBLE_SOURCE_NAME,
    analyze_audible_capture,
    enable_audible_worklet,
    finish_audible_capture,
    install_audible_capture,
)
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_js_condition
from tests.e2e.playback_helpers import audio_probe_js, install_audio_probe, stop_audio, trusted_click
from tests.e2e.test_editor_real_media_repeat_workflow import open_real_media_editor, wait_for_real_playback

pytestmark = [pytest.mark.shared_desktop]


def _wait_for_audio_ready(editor) -> None:
    trusted_pointer_to_selector(editor.web, button_selector("play"), click=False)
    wait_for_js_condition(
        editor.web,
        "window.__snappyTest?.readiness(0)?.state ?? null",
        lambda state: state == "ready",
        timeout=10.0,
    )


def test_audible_wav_playback_emits_the_requested_source_prefix(anki_mw) -> None:
    """Real browser playback emits addressable, non-silent PCM from the start of the file."""
    enable_audible_worklet(anki_mw)
    _media_dir, _source, _note, editor, parent = open_real_media_editor(
        anki_mw, AUDIBLE_FIXTURE_DIR / AUDIBLE_SOURCE_NAME, repeat_playback_by_default=False
    )
    try:
        _wait_for_audio_ready(editor)
        install_audio_probe(editor)
        install_audible_capture(editor, max_duration_ms=1200)

        trusted_click(editor, button_selector("play"))
        wait_for_real_playback(editor)
        wait_for_js_condition(
            editor.web,
            audio_probe_js(),
            lambda value: value is not None and value["currentTimeMs"] >= 600,
            timeout=5.0,
        )
        stop_audio(editor)
        capture = finish_audible_capture(editor)

        health = {key: value for key, value in capture.items() if key != "samples"}
        assert capture["totalFrames"] >= capture["sampleRate"] * 0.45, health
        verdict = analyze_audible_capture(
            capture,
            contract=[
                {
                    "kind": "segment",
                    "source": AUDIBLE_SOURCE_NAME,
                    "startMs": 0,
                    "endMs": 600,
                    "startPositionToleranceMs": 55,
                    "endPositionToleranceMs": 140,
                }
            ],
            manifest_path=AUDIBLE_MANIFEST,
            source_file_name=AUDIBLE_SOURCE_NAME,
            options={"durationToleranceMs": 140, "maxLeadingSilenceMs": 250},
        )
        assert verdict["pass"], verdict
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
