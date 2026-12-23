"""Shorten Pauses with Silero, and with a clip cleaned by DPDFNet searched for the pauses (F-TB-13, F-OPS-10..11).

Ported from the original's e2e/test_editor_deep_filter_pause_workflow.py. DPDFNet is linked into the engine, so the
manifest names no program of its own for it.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, ffmpeg_tool
from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone_silence_tone, wait_for_js_condition
from tests.e2e.pause_helpers import remove_runs_of, runs_of
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_split_buttons_workflow import split_menu_selector, split_part, wait_for_status
from tests.media_oracles import probe_audio


def test_shorten_pauses_uses_dpdfnet_analysis_and_retains_artifacts(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_shorten_pause_source.wav"
    generate_tone_silence_tone(source)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, pause_silencedetect_preprocess_denoise=True, show_ffmpeg_commands=True)
    before = runs_of(source)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("remove-pauses"), timeout=10.0)
        generated = media_dir / wait_for_generated_file(note, media_dir, source.name)

        source_s = probe_audio(ffmpeg_tool("ffprobe"), source).duration_s
        generated_s = probe_audio(ffmpeg_tool("ffprobe"), generated).duration_s
        assert source.read_bytes() == original_bytes
        assert 0.650 <= generated_s <= 1.050
        assert generated_s < source_s - 0.350

        (run,) = runs_of(source) - before
        for name in (
            "01_working_original.wav",
            "02_denoised_analysis.wav",
            "04_detection_stderr.txt",
            "04_detected_pause_intervals.json",
            "04_removed_intervals.json",
            "05_timeline.json",
            "06_filter_complex.ffscript",
            "07_final_output.wav",
            "manifest.json",
        ):
            assert (run / name).is_file(), name
        assert (run / "07_final_output.wav").read_bytes() == generated.read_bytes()

        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        argv = {stage["name"]: " ".join(stage["argv"]) for stage in manifest["stages"]}
        assert "02_denoised_analysis.wav" in argv["detect_silence"]
        assert "01_working_original.wav" in argv["render_final_output"]
        assert "06_filter_complex.ffscript" in argv["render_final_output"]
        assert "01_working_original.wav" in argv["preprocess_pause_analysis_denoise"]
        assert manifest["silence_intervals"]
        assert manifest["pause_preprocessing"]["enabled"] is True
        assert manifest["pause_preprocessing"]["implementation"] == "dpdfnet"
        assert manifest["pause_detection_parameters"]["algorithm"] == "silencedetect"
        assert manifest["pause_detection_parameters"]["preprocess_denoise"] is True
        assert not [segment for segment in manifest["timeline"] if segment["kind"] == "pause"]
        assert all(segment["speed_factor"] == 1.0 for segment in manifest["timeline"])
        assert "atempo=" not in (run / "06_filter_complex.ffscript").read_text(encoding="utf-8")
    finally:
        editor.set_note(None)
        parent.close()
        remove_runs_of(source)


def test_shorten_pauses_with_silero_keeps_the_spoken_word(anki_mw) -> None:
    """Not in the original's e2e: its Linux had no Silero. The word's place is what sherpa-onnx-vad prints for it."""
    media_dir = Path(anki_mw.col.media.dir())
    source = real_mp3(anki_mw, "editor_silero_source.mp3")
    note = basic_audio_note(anki_mw, source.name)
    saved = {"pause_detection_algorithm": "silencedetect", "pause_aggressiveness": "normal"}
    configure(anki_mw, **saved)
    before = runs_of(source)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("remove-pauses"), timeout=5.0)
        click_selector(editor.web, split_part("remove-pauses", "pause-detection-algorithm-silero_vad"), timeout=5.0)
        generated = click_and_wait_for_new_file(editor, note, media_dir, "remove-pauses", source.name)
        wait_for_status(editor, "Shortened pauses with Normal level.")
        assert 0.75 <= probe_audio(ffmpeg_tool("ffprobe"), media_dir / generated).duration_s <= 0.9

        (run,) = runs_of(source) - before
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        assert [stage["name"] for stage in manifest["stages"]] == [
            "render_working_original",
            "prepare_silero_vad_input",
            "silero_vad_analysis",
            "render_final_output",
        ]
        assert manifest["operation"] == "silero_vad_pause_removal"
        assert manifest["pause_preprocessing"]["enabled"] is False
        assert manifest["config"]["pause_detection_algorithm"] == "silero_vad"
        (word,) = json.loads((run / "04_silero_speech_intervals.json").read_text(encoding="utf-8"))
        assert abs(word["start_ms"] - 540) <= 40 and abs(word["end_ms"] - 1342) <= 40
        config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
        assert {key: config[key] for key in saved} == saved
    finally:
        editor.set_note(None)
        parent.close()
        remove_runs_of(source)


def test_shorten_pauses_invalid_source_leaves_note_unchanged(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_shorten_pause_failure_source.wav"
    source.write_bytes(b"not an audio file")
    original_field = f"Prompt [sound:{source.name}]"
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, pause_silencedetect_preprocess_denoise=True)
    before = runs_of(source)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("remove-pauses"), timeout=10.0)
        wait_for_js_condition(
            editor.web, status_js(), lambda value: value is not None and "Invalid data" in value, timeout=10.0
        )
        status = "document.querySelector('.sae-status')"
        kind = wait_for_js_condition(
            editor.web, f"{status}?.dataset.kind", lambda value: value is not None, timeout=5.0
        )
        assert kind == "error"
        title = wait_for_js_condition(
            editor.web, f"{status}.getAttribute('title') || ''", lambda value: value is not None, timeout=5.0
        )
        assert title == ""
        assert note.fields[0] == original_field
        assert sound_filename(note.fields[0]) == source.name
        assert runs_of(source) == before
        assert not list(media_dir.glob("editor_shorten_pause_failure_source__aqe_*"))
    finally:
        editor.set_note(None)
        parent.close()
        remove_runs_of(source)


def test_shorten_pauses_accumulates_with_the_other_edits_of_the_same_file(anki_mw) -> None:
    """Not in the original's e2e. F-OPS-05: each edit renders the base file anew, so a second cut goes no deeper."""
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "pause_accumulates_source.wav"
    generate_tone_silence_tone(source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, pause_detection_algorithm="silencedetect", pause_silencedetect_preprocess_denoise=False)
    editor, parent = open_editor(anki_mw, note)

    def seconds(filename: str) -> float:
        return probe_audio(ffmpeg_tool("ffprobe"), media_dir / filename).duration_s

    try:
        wait_for_single_controls(editor, source.name)
        once = click_and_wait_for_new_file(editor, note, media_dir, "remove-pauses", source.name)
        assert seconds(once) < seconds(source.name) - 0.2
        twice = click_and_wait_for_new_file(editor, note, media_dir, "remove-pauses", once)
        assert abs(seconds(twice) - seconds(once)) < 0.01
        faster = click_and_wait_for_new_file(editor, note, media_dir, "faster", twice)
        assert abs(seconds(faster) - seconds(once) / 1.5) < 0.05
        slower = click_and_wait_for_new_file(editor, note, media_dir, "slower", faster)
        assert abs(seconds(slower) - seconds(once)) < 0.01
    finally:
        editor.set_note(None)
        parent.close()
        remove_runs_of(source)
