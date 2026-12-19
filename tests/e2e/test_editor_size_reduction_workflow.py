"""Compress Audio (F-TB-12, F-OPS-18) with the real engine.

The first test is ported from the original's e2e/test_editor_size_reduction_workflow.py; its `aqe-split-*`
test ids are `sae-split-*` here.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.media_oracles import probe_audio


def high_bitrate_mp3(path: Path, duration_s: float = 2.0) -> None:
    generate_tone(path, duration_s, "-vn", "-ac", "2", "-ar", "48000", "-codec:a", "libmp3lame", "-b:a", "192k")


def part_selector(name: str, ord_: int = 0) -> str:
    return f'[data-testid="sae-split-{ord_}-reduce-size-{name}"]'


def open_popover(editor, ord_: int = 0) -> None:
    click_selector(editor.web, f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-menu="reduce-size"]', timeout=5.0)


def test_compress_audio_button_renders_compressed_mp3_with_real_ffmpeg(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_size_reduce_source.mp3"
    high_bitrate_mp3(source)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, size_reduction_mode="normal")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("reduce-size"), timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_js_condition(
            editor.web, status_js(), lambda value: value == "Compressed audio with Normal level.", timeout=10.0
        )

        generated_path = media_dir / generated_name
        assert generated_name.endswith(".mp3")
        assert generated_path.stat().st_size < len(original_bytes)
        assert source.read_bytes() == original_bytes
        output = probe_audio(ffmpeg_tool("ffprobe"), generated_path)
        assert (output.codec, output.sample_rate, output.channels) == ("mp3", 32000, 1)
    finally:
        editor.set_note(None)
        parent.close()


def test_compress_popover_shows_the_source_and_applies_the_fields_level_and_caps(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_size_reduce_caps.mp3"
    high_bitrate_mp3(source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        open_popover(editor)
        click_selector(editor.web, part_selector("preset-gentle"), timeout=5.0)
        run_js(
            editor.web,
            f"(() => {{ const d = document.querySelector({part_selector('size-reduction-advanced-params')!r});"
            " d.open = true; d.dispatchEvent(new Event('toggle')); })()",
        )
        size = source.stat().st_size
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({part_selector('size-reduction-source-metadata')!r})?.textContent",
            lambda value: (
                bool(value)
                and value.startswith("Current: 192 kbps, 48000 Hz, channels 2, size ")
                and value.endswith(f"({size:,} bytes)")
            ),
            timeout=10.0,
        )
        run_js(
            editor.web,
            f"(() => {{ const s = document.querySelector({part_selector('size-reduction-channels')!r});"
            " s.value = '1'; s.dispatchEvent(new Event('change', { bubbles: true })); })()",
        )
        click_selector(editor.web, part_selector("run-reduce-size"), timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_js_condition(
            editor.web, status_js(), lambda value: value == "Compressed audio with Gentle level.", timeout=10.0
        )
        output = probe_audio(ffmpeg_tool("ffprobe"), media_dir / generated_name)
        assert (output.sample_rate, output.channels) == (44100, 1)

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == source.name,
            timeout=10.0,
            message="undo did not restore the source",
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_audio_already_compact_is_left_unchanged_and_says_so(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_size_reduce_compact.mp3"
    generate_tone(source, 1.0, "-vn", "-ac", "1", "-ar", "16000", "-codec:a", "libmp3lame", "-b:a", "24k")
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, size_reduction_mode="aggressive")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("reduce-size"), timeout=5.0)
        wait_for_js_condition(
            editor.web,
            status_js(),
            lambda value: value == "AQE-AUDIO-001: Audio is already compact for aggressive size reduction.",
            timeout=10.0,
        )
        assert sound_filename(note.fields[0]) == source.name
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({button_selector('reduce-size')!r}).disabled",
            lambda value: value is False,
        )
    finally:
        editor.set_note(None)
        parent.close()
