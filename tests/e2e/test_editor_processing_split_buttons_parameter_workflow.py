"""Grouped split buttons apply the field's own values without changing settings (F-SPL-01, F-TB-16, F-TB-17).

Ported from the original's e2e/test_editor_processing_split_buttons_parameter_workflow.py. Its pause scenario
comes with Shorten Pauses.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, ffmpeg_tool
from tests.e2e.editor_helpers import (
    basic_audio_note,
    click_and_wait_for_new_file,
    open_editor,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone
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
