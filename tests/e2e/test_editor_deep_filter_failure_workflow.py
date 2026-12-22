"""Denoise with Standard against the original's own program, and when it fails (F-OPS-12, F-OPS-16).

Ported from the original's e2e/test_editor_deep_filter_failure_workflow.py. It ran `deep-filter -D --pf` beside the
add-on and compared bytes; here the program's output is a stored golden, and SPEC §8.3 allows float rounding.
"""

from __future__ import annotations

import math
import shutil
import wave
from array import array
from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    status_js,
    wait_for_generated_file,
)
from tests.e2e.helpers import click_selector, wait_for_js_condition
from tests.e2e.playback_helpers import configure

AUDIO = Path(__file__).parent / "fixtures" / "audio"
SAMPLE = AUDIO / "3d8ca69aee6_input_48k_mono.wav"
DEEP_FILTER_OUTPUT = AUDIO / "3d8ca69aee6_deep_filter_pf.wav"


def samples(path: Path) -> array[int]:
    with wave.open(str(path)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 48000)
        return array("h", wav.readframes(wav.getnframes()))


def test_standard_denoise_menu_matches_direct_deep_filter_output(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / SAMPLE.name
    shutil.copyfile(SAMPLE, source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, deep_filter_post_filter=True, show_ffmpeg_commands=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("denoise"), timeout=5.0)
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        got, want = samples(media_dir / generated_name), samples(DEEP_FILTER_OUTPUT)
        assert len(got) == len(want)
        rms = math.sqrt(sum((a - b) ** 2 for a, b in zip(got, want, strict=True)) / len(want))
        assert 20 * math.log10(max(rms, 1e-9) / 32768) <= -80
    finally:
        editor.set_note(None)
        parent.close()


def test_standard_denoise_failure_leaves_note_unchanged(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_standard_denoise_failure_source.wav"
    source.write_bytes(b"not an audio file")
    original_field = f"Prompt [sound:{source.name}]"
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, deep_filter_post_filter=True)

    editor, parent = open_editor(anki_mw, note)
    try:
        click_selector(editor.web, button_selector("denoise"), timeout=10.0)
        wait_for_js_condition(
            editor.web, status_js(), lambda value: value is not None and "Invalid data" in value, timeout=10.0
        )
        wait_for_js_condition(
            editor.web,
            status_js(),
            lambda value: "Open Settings > Diagnostics to copy logs for the developer." in value,  # F-OPS-16
            timeout=1.0,
        )
        kind = wait_for_js_condition(
            editor.web,
            "document.querySelector('.sae-status')?.dataset.kind",
            lambda value: value is not None,
            timeout=5.0,
        )
        assert kind == "error"
        assert note.fields[0] == original_field
        assert not list(media_dir.glob("editor_standard_denoise_failure_source__aqe_*"))
    finally:
        editor.set_note(None)
        parent.close()
