"""Split buttons apply the field's own values without changing settings (F-SPL-01, F-TB-13, F-TB-16, F-TB-17).

Ported from the original's e2e/test_editor_processing_split_buttons_parameter_workflow.py.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, ffmpeg_tool
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import (
    basic_audio_note,
    click_and_wait_for_new_file,
    open_editor,
    wait_for_generated_file,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone
from tests.e2e.pause_helpers import remove_runs_of, runs_of
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_split_buttons_workflow import split_menu_selector, split_part, wait_for_status
from tests.media_oracles import probe_audio


def duration_s(path: Path) -> float:
    return probe_audio(ffmpeg_tool("ffprobe"), path).duration_s


def test_grouped_volume_and_speed_split_buttons_apply_local_values_without_changing_settings(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_split_volume_speed_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, volume_step_db=15, speed_step=1.5)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("volume-up"), timeout=5.0)
        click_selector(editor.web, split_part("volume-up", "preset-6"), timeout=5.0)
        volume_down = click_and_wait_for_new_file(editor, note, media_dir, "volume-down", source.name)
        wait_for_status(editor, "Decreased volume by 6 dB.")
        volume = click_and_wait_for_new_file(editor, note, media_dir, "volume-up", volume_down)
        wait_for_status(editor, "Increased volume by 6 dB.")

        click_selector(editor.web, split_menu_selector("faster"), timeout=5.0)
        click_selector(editor.web, split_part("faster", "preset-2"), timeout=5.0)
        slower = click_and_wait_for_new_file(editor, note, media_dir, "slower", volume)
        wait_for_status(editor, "Decreased speed to x2.")
        faster = click_and_wait_for_new_file(editor, note, media_dir, "faster", slower)
        wait_for_status(editor, "Increased speed to x2.")

        config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
        assert config["volume_step_db"] == 15
        assert config["speed_step"] == 1.5
        assert duration_s(media_dir / slower) > duration_s(media_dir / volume)
        assert duration_s(media_dir / faster) < duration_s(media_dir / slower)
    finally:
        editor.set_note(None)
        parent.close()


def test_pause_split_button_applies_local_aggressiveness_without_changing_settings(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_split_pause_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    saved = {
        "pause_detection_algorithm": "silencedetect",
        "pause_aggressiveness": "normal",
        "pause_silencedetect_threshold_db": -45,
        "pause_silencedetect_min_silence_seconds": 0.30,
        "pause_silencedetect_min_speech_seconds": 0.10,
        "pause_silencedetect_preprocess_denoise": True,
    }
    configure(anki_mw, **saved)
    before = runs_of(source)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("remove-pauses"), timeout=5.0)
        click_selector(editor.web, split_part("remove-pauses", "preset-aggressive"), timeout=5.0)
        generated = click_and_wait_for_new_file(editor, note, media_dir, "remove-pauses", source.name)
        wait_for_status(editor, "Shortened pauses with Aggressive level.")

        (run,) = runs_of(source) - before
        used = json.loads((run / "manifest.json").read_text(encoding="utf-8"))["config"]
        assert {key: used[key] for key in saved} == {
            "pause_detection_algorithm": "silencedetect",
            "pause_aggressiveness": "aggressive",
            "pause_silencedetect_threshold_db": -52,
            "pause_silencedetect_min_silence_seconds": 0.14,
            "pause_silencedetect_min_speech_seconds": 0.04,
            "pause_silencedetect_preprocess_denoise": True,
        }
        config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
        assert {key: config[key] for key in saved} == saved
        assert f"[sound:{generated}]" in note.fields[0]
    finally:
        editor.set_note(None)
        parent.close()
        remove_runs_of(source)


def test_pitch_hum_split_button_hums_an_ogg_recording_with_the_fields_mode(anki_mw) -> None:
    """Not in the original's e2e. SPEC C10: the original could not hum Ogg files."""
    media_dir = Path(anki_mw.col.media.dir())
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, pitch_hum_mode="direct")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("pitch-hum"), timeout=5.0)
        click_selector(editor.web, split_part("pitch-hum", "preset-pitch_tier"), timeout=5.0)
        click_selector(editor.web, split_part("pitch-hum", "run-pitch-hum"), timeout=5.0)
        generated = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, "Rendered pitch hum with PitchTier mode.")
        assert generated.endswith(".ogg")
        ffprobe = ffmpeg_tool("ffprobe")
        hum, speech = probe_audio(ffprobe, media_dir / generated), probe_audio(ffprobe, source)
        assert abs(hum.duration_s - speech.duration_s) <= 0.05
        assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["pitch_hum_mode"] == "direct"
    finally:
        editor.set_note(None)
        parent.close()
