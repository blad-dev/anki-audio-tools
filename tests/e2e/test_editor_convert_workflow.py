"""Convert and Folder: a new file in another format, the playback recovery, and revealing the file (F-TB-08,
F-TB-11, F-OPS-17, F-PLY-05).

The first two tests are ported from the original's e2e/test_editor_convert_workflow.py; its `aqe-split-*`
test ids are `sae-split-*` here.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, ffmpeg_tool, import_runtime_addon_module
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure, trusted_click, wait_for_playback

CONVERT_MENU = '.sae-controls[data-sae-ord="0"] [data-sae-menu="convert"]'


def wait_for_generated_audio(note, media_dir: Path, previous_name: str, *, suffix: str, timeout: float = 30.0) -> str:
    def current_generated() -> str | None:
        filename = sound_filename(note.fields[0])
        if filename != previous_name and filename.endswith(suffix) and (media_dir / filename).is_file():
            return filename
        return None

    wait_for_condition(lambda: current_generated() is not None, timeout=timeout, message=f"no generated {suffix} audio")
    generated = current_generated()
    assert generated is not None
    return generated


def codec_of(path: Path) -> str:
    probe = [str(ffmpeg_tool("ffprobe")), "-v", "error", "-select_streams", "a:0"]
    probe += ["-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path)]
    return subprocess.run(probe, check=True, capture_output=True, text=True).stdout.strip()


def wait_for_status(editor, text: str, timeout: float = 30.0) -> None:
    wait_for_js_condition(editor.web, status_js(), lambda value: value is not None and text in value, timeout=timeout)


def test_editor_convert_split_button_creates_selected_format_without_changing_settings(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_convert_source.wav"
    generate_tone(source, 1.0)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, output_format="mp3")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, CONVERT_MENU, timeout=5.0)
        click_selector(editor.web, '[data-testid="sae-split-0-convert-preset-flac"]', timeout=5.0)
        click_selector(editor.web, button_selector("convert"), timeout=5.0)
        generated_name = wait_for_generated_audio(note, media_dir, source.name, suffix=".flac")
        wait_for_status(editor, "Converted audio to FLAC.")
        assert source.read_bytes() == original_bytes
        assert codec_of(media_dir / generated_name) == "flac"
        assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["output_format"] == "mp3"
    finally:
        editor.set_note(None)
        parent.close()


def test_editor_convert_same_extension_notifies_and_leaves_field_unchanged(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_convert_noop.mp3"
    generate_tone(source, 1.0)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, output_format="mp3")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("convert"), timeout=5.0)
        wait_for_status(editor, "Already in MP3 format.", timeout=5.0)
        assert sound_filename(note.fields[0]) == source.name
        assert source.read_bytes() == original_bytes
        assert sorted(path.name for path in media_dir.iterdir() if path.name.startswith("editor_convert_noop")) == [
            source.name
        ]
    finally:
        editor.set_note(None)
        parent.close()


def test_unplayable_audio_offers_convert_to_mp3_which_plays_and_undoes(anki_mw) -> None:
    """F-PLY-05 without the M2 graph: the page cannot play AAC, so it offers the MP3; undo brings the M4A back."""
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_unplayable_source.m4a"
    generate_tone(source, 1.0, "-c:a", "aac")
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, output_format="flac", repeat_playback_by_default=False)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        trusted_click(editor, button_selector("play"))  # a script click is no gesture: play() is refused
        wait_for_status(editor, "AQE-PLAYBACK-002", timeout=10.0)
        assert sound_filename(note.fields[0]) == source.name

        click_selector(editor.web, '[data-testid="sae-convert-to-mp3-0"]', timeout=5.0)
        generated = wait_for_generated_audio(note, media_dir, source.name, suffix=".mp3")
        wait_for_playback(editor, lambda state: state["src"] == generated and state["state"] == "playing")
        wait_for_status(editor, "Converted audio to MP3.")
        assert codec_of(media_dir / generated) == "mp3"

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == source.name, timeout=10.0, message="undo did not restore the M4A"
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_folder_button_reveals_the_current_audio_file(anki_mw, monkeypatch) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_reveal_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)
    revealed: list[Path] = []
    monkeypatch.setattr(import_runtime_addon_module(".file_reveal"), "reveal", revealed.append)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("show-file"), timeout=5.0)
        wait_for_status(editor, f"Showing {source.name} in folder", timeout=5.0)
        assert revealed == [source]
        assert sound_filename(note.fields[0]) == source.name
    finally:
        editor.set_note(None)
        parent.close()
