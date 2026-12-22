"""Shorten Pauses with the pauses looked for in a clip cleaned by DPDFNet (F-TB-13, F-OPS-10, F-OPS-11).

Ported from the original's e2e/test_editor_deep_filter_pause_workflow.py. DPDFNet is linked into the engine, so the
manifest names no program of its own for it.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
)
from tests.e2e.helpers import click_selector, generate_tone_silence_tone, wait_for_js_condition
from tests.e2e.pause_helpers import remove_runs_of, runs_of
from tests.e2e.playback_helpers import configure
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
