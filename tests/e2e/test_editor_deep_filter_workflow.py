"""Denoise with Standard, DeepFilterNet (F-TB-14, F-OPS-12), and with RNNoise (F-OPS-13), with the real engine.

Ported from the original's e2e/test_editor_deep_filter_workflow.py; its `aqe-split-0-denoise-standard-*` test ids are
`sae-split-0-denoise-*` here. The RNNoise test is new: the original had none.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from tests.e2e.conftest import ffmpeg_tool, import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    three_audio_field_note,
    wait_for_generated_file,
)
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_track
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.media_oracles import probe_audio

SAMPLE = Path(__file__).parent / "fixtures" / "audio" / "3d8ca69aee6_input_48k_mono.wav"
CLEANED = "Cleaned audio: Standard."


def wait_for_status(editor, text: str) -> None:
    wait_for_js_condition(editor.web, status_js(), lambda value: value == text, timeout=10.0)


def denoise_from_the_menu(editor) -> None:
    click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]', timeout=10.0)
    wait_for_js_condition(
        editor.web,
        "document.querySelector('.sae-popover[data-kind=\"denoise\"]') !== null",
        lambda value: value is True,
        timeout=5.0,
    )
    click_selector(editor.web, button_selector("denoise"), timeout=5.0)


def undo_to(editor, note, filename: str) -> None:
    click_selector(editor.web, button_selector("undo"), timeout=5.0)
    wait_for_condition(
        lambda: sound_filename(note.fields[0]) == filename,
        timeout=5.0,
        message="Undo did not restore the original audio reference after Denoise",
    )


def test_standard_denoise_menu_runs_deep_filter_and_is_undoable(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_standard_denoise_source.wav"
    generate_tone(source, 1.2)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, deep_filter_post_filter=True, show_ffmpeg_commands=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        click_selector(editor.web, button_selector("denoise"), timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, CLEANED)

        assert generated_name.endswith(".wav")
        assert source.read_bytes() == original_bytes
        output = probe_audio(ffmpeg_tool("ffprobe"), media_dir / generated_name)
        assert abs(output.duration_s - 1.2) < 0.25

        wait_for_track(editor, lambda state: state["sourceFilename"] == generated_name and state["cursorMs"] == 0)

        undo_to(editor, note, source.name)
        wait_for_status(editor, "Undid: Original audio.")
    finally:
        editor.set_note(None)
        parent.close()


def test_standard_denoise_menu_click_then_undo_and_redo_restores_reference(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_standard_denoise_menu_undo_source.wav"
    generate_tone(source, 1.2)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, deep_filter_post_filter=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        denoise_from_the_menu(editor)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, CLEANED)

        undo_to(editor, note, source.name)
        wait_for_status(editor, "Undid: Original audio.")

        click_selector(editor.web, button_selector("redo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == generated_name,
            timeout=5.0,
            message="Redo did not restore the Standard denoise output",
        )
        wait_for_status(editor, f"Redid: {CLEANED}")
    finally:
        editor.set_note(None)
        parent.close()


def test_standard_denoise_menu_undo_with_user_meta_settings(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "editor_standard_denoise_user_meta_source.wav"
    generate_tone(source, 1.2)
    denoise_and_undo_with_user_meta_settings(anki_mw, source)


def test_standard_denoise_menu_undo_with_user_meta_settings_on_local_sample(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / SAMPLE.name
    shutil.copyfile(SAMPLE, source)
    denoise_and_undo_with_user_meta_settings(anki_mw, source)


def denoise_and_undo_with_user_meta_settings(anki_mw, source: Path) -> None:
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, deep_filter_post_filter=True, repeat_playback_by_default=False, show_graph_by_default=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_track(editor, lambda state: state["sourceFilename"] == source.name)
        denoise_from_the_menu(editor)
        generated_name = wait_for_generated_file(note, source.parent, source.name)
        wait_for_track(editor, lambda state: state["sourceFilename"] == generated_name and state["cursorMs"] == 0)
        undo_to(editor, note, source.name)
    finally:
        editor.set_note(None)
        parent.close()


def test_standard_denoise_menu_undo_with_user_meta_settings_and_multiple_audio_fields(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = [media_dir / f"editor_standard_denoise_multi_{name}.wav" for name in ("one", "two", "three")]
    for index, source in enumerate(sources):
        generate_tone(source, 0.8 + index * 0.1)
    note = three_audio_field_note(anki_mw, tuple(source.name for source in sources))
    configure(anki_mw, deep_filter_post_filter=True, repeat_playback_by_default=False, show_graph_by_default=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_track(editor, lambda state: state["sourceFilename"] == sources[2].name, ord_=2)
        denoise_from_the_menu(editor)
        generated_name = wait_for_generated_file(note, media_dir, sources[0].name)
        wait_for_track(editor, lambda state: state["sourceFilename"] == generated_name and state["cursorMs"] == 0)
        wait_for_track(editor, lambda state: state["sourceFilename"] == sources[2].name, ord_=2)
        undo_to(editor, note, sources[0].name)
    finally:
        editor.set_note(None)
        parent.close()


def test_rnnoise_from_the_menu_keeps_the_sources_format_and_is_undoable(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_rnnoise_source.mp3"
    generate_tone(source, 1.2)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]', timeout=10.0)
        click_selector(editor.web, '[data-testid="sae-split-0-denoise-preset-rnnoise"]', timeout=5.0)
        click_selector(editor.web, '[data-testid="sae-split-0-denoise-run-denoise"]', timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, "Cleaned audio: Light, fast.")

        before, after = (
            probe_audio(ffmpeg_tool("ffprobe"), media_dir / name) for name in (source.name, generated_name)
        )
        assert generated_name.endswith(".mp3")
        assert (after.sample_rate, after.channels) == (before.sample_rate, before.channels)
        assert abs(after.duration_s - before.duration_s) < 0.1
        undo_to(editor, note, source.name)
    finally:
        editor.set_note(None)
        parent.close()


def test_dpdfnet_from_the_menu_uses_the_chosen_aggressiveness_and_is_undoable(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_dpdfnet_source.mp3"
    generate_tone(source, 1.2)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]', timeout=10.0)
        for choice in ("preset-dpdfnet", "dpdfnet-aggressiveness-18", "run-denoise"):
            click_selector(editor.web, f'[data-testid="sae-split-0-denoise-{choice}"]', timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, "Cleaned audio: Speech, strong (Aggressive).")

        before, after = (
            probe_audio(ffmpeg_tool("ffprobe"), media_dir / name) for name in (source.name, generated_name)
        )
        assert generated_name.endswith(".mp3")
        assert (after.sample_rate, after.channels) == (before.sample_rate, before.channels)
        assert abs(after.duration_s - before.duration_s) < 0.1
        undo_to(editor, note, source.name)
    finally:
        editor.set_note(None)
        parent.close()


def test_spleeter_from_the_menu_makes_the_vocals_and_is_undoable(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = real_clip(anki_mw, name="editor_spleeter_source.ogg")
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]', timeout=10.0)
        for choice in ("preset-voice_only", "run-denoise"):
            click_selector(editor.web, f'[data-testid="sae-split-0-denoise-{choice}"]', timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        wait_for_status(editor, "Cleaned audio: Voice without music.")

        before, after = (
            probe_audio(ffmpeg_tool("ffprobe"), media_dir / name) for name in (source.name, generated_name)
        )
        assert (after.sample_rate, after.channels) == (before.sample_rate, before.channels)
        assert abs(after.duration_s - before.duration_s) < 0.1
        undo_to(editor, note, source.name)
    finally:
        editor.set_note(None)
        parent.close()


def test_stop_ends_a_long_edit_and_the_next_one_works(anki_mw) -> None:
    """SPEC C32: the engine really stops, the note stays, and no file is left behind."""
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_stop_source.wav"
    subprocess.run(
        [ffmpeg_tool("ffmpeg"), "-v", "error", "-y", "-stream_loop", "80", "-i", str(SAMPLE), str(source)], check=True
    )
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, denoise_algorithm="dpdfnet")
    runtime = import_runtime_addon_module(".runtime")
    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("denoise"), timeout=10.0)
        click_selector(editor.web, '[data-testid="sae-stop-0"]', timeout=5.0)
        stopped = time.monotonic()
        wait_for_status(editor, "Stopped. The note is as it was.")
        assert sound_filename(note["Front"]) == source.name
        # The engine is free at once: a short edit of the same file would otherwise wait for the long one.
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        made = wait_for_generated_file(note, media_dir, source.name)
        assert time.monotonic() - stopped < 8.0
        assert [path.name for path in media_dir.glob("editor_stop_source__*")] == [made]
        # Of this test's: Windows may still hold a file of another one, which goes when Anki closes.
        assert list(runtime._output_dir.glob(f"{source.stem}*")) == []
    finally:
        configure(anki_mw, denoise_algorithm="standard")
        editor.set_note(None)
        parent.close()
