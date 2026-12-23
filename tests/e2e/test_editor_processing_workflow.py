"""Editor processing: edits change the decoded audio as the original's did; command status (F-OPS-05..09, F-STA-01).

Ported from the original's e2e/test_editor_processing_workflow.py.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.e2e.conftest import _canonical_default_config, _save_config_through_runtime_path, ffmpeg_tool
from tests.e2e.editor_helpers import (
    basic_audio_note,
    click_and_wait_for_new_file,
    open_editor,
    wait_for_single_controls,
)
from tests.e2e.helpers import (
    generate_tone,
    generate_tone_silence_tone,
    run_js,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure
from tests.media_oracles import db_ratio, decode_mono_f32, difference_rms, probe_audio, rms, window_rms

STATUS = "document.querySelector('.sae-controls[data-sae-ord=\"0\"] .sae-status')"
FINAL_STATUS = {
    "slower": "Decreased speed to x1.5.",
    "faster": "Increased speed to x1.5.",
    "volume-down": "Decreased volume by 15 dB.",
    "volume-up": "Increased volume by 15 dB.",
    "remove-pauses": "Shortened pauses with Normal level.",
    "pitch-hum": "Rendered pitch hum with Pitch-to-hum mode.",
}

# The original's toolbar under its e2e config.
SHIPPED_TOOLBAR_LABELS = [
    "Play", "Options", "Graph", "Options", "Folder", "Share", "Options", "Denoise", "Options",
    "Shorten Pauses", "Options", "Slower", "Faster", "Options", "Volume -", "Volume +", "Options",
    "Back", "Forward", "Pitch Hum", "Options", "Convert", "Options", "Compress Audio", "Options",
    "Undo", "Options", "Redo", "Options", "Settings",
]  # fmt: skip


def test_processing_toolbar_exposes_the_shipped_operation_contract(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_each_button_source.wav"
    generate_tone(source, 2.0)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, audio_processing_presets=[])  # as in the original's e2e config
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        state = wait_for_js_condition(
            editor.web,
            """
            (() => {
              const buttons = Array.from(document.querySelectorAll('.sae-controls .sae-button'))
                .filter((node) => getComputedStyle(node).display !== 'none' && node.getClientRects().length > 0);
              return {
                labels: buttons.map((node) => node.dataset.saeMenu ? 'Options'
                  : (node.getAttribute('aria-label') || node.textContent || '').trim()),
                iconsPerButton: buttons.map((node) => node.querySelectorAll('svg').length),
                strokes: buttons.flatMap((button) => Array.from(button.querySelectorAll('svg'))
                  .map((node) => node.getAttribute('stroke') || '')),
              };
            })()
            """,
            lambda value: isinstance(value, dict) and len(value["labels"]) > 0,
            timeout=5.0,
        )
        assert state["labels"] == SHIPPED_TOOLBAR_LABELS
        assert state["iconsPerButton"] == [1 if label == "Options" else 0 for label in state["labels"]]
        assert state["strokes"] and all(stroke == "currentColor" for stroke in state["strokes"])
        assert source.read_bytes() == original_bytes
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("wrapped", [False, True], ids=["plain", "wrapped by another add-on"])
def test_an_edit_leaves_the_other_fields_as_they_were(anki_mw, wrapped: bool) -> None:
    # Anki's setFields took pairs before 26.08 and takes two lists since: the wrong one made "Back" an "a".
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_other_fields.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    note["Back"] = "Back <b>side</b> &amp; more"
    anki_mw.col.update_note(note)
    editor, parent = open_editor(anki_mw, note)
    try:
        if wrapped:
            wait_for_single_controls(editor, source.name)
            wrap = "(() => { const anki = window.setFields; window.setFields = (...a) => anki(...a); return true; })()"
            assert wait_for_js(editor.web, wrap)
        name = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_condition(  # Anki saves what the page holds a moment later
            lambda: name in anki_mw.col.get_note(note.id)["Front"], timeout=5.0, message="the edit was not saved"
        )
        end = time.monotonic() + 1.0
        wait_for_condition(lambda: time.monotonic() > end, timeout=5.0)
        saved = anki_mw.col.get_note(note.id)
        assert saved["Back"] == "Back <b>side</b> &amp; more"
        assert saved["Front"] == f"Prompt [sound:{name}]"
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("command", ["slower", "faster", "volume-down", "volume-up", "remove-pauses", "pitch-hum"])
def test_processing_button_changes_decoded_audio_semantics(anki_mw, command: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"editor_semantic_{command}.wav"
    if command in ("remove-pauses", "pitch-hum"):
        generate_tone_silence_tone(source)
    else:
        generate_tone(source, 2.0)
    original_bytes = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        output = media_dir / click_and_wait_for_new_file(editor, note, media_dir, command, source.name)
        wait_for_js_condition(editor.web, f"{STATUS}.textContent", lambda text: text == FINAL_STATUS[command])

        ffmpeg = ffmpeg_tool("ffmpeg")
        source_probe = probe_audio(ffmpeg_tool("ffprobe"), source)
        output_probe = probe_audio(ffmpeg_tool("ffprobe"), output)
        source_pcm = decode_mono_f32(ffmpeg, source)
        output_pcm = decode_mono_f32(ffmpeg, output)
        if command == "slower":
            assert output_probe.duration_s / source_probe.duration_s == pytest.approx(1.5, abs=0.12)
        elif command == "faster":
            assert output_probe.duration_s / source_probe.duration_s == pytest.approx(2 / 3, abs=0.08)
        elif command == "volume-down":
            assert db_ratio(rms(source_pcm), rms(output_pcm)) == pytest.approx(-15.0, abs=0.8)
        elif command == "remove-pauses":
            assert output_probe.duration_s < source_probe.duration_s - 0.18
            assert rms(output_pcm) > 0.01
        elif command == "volume-up":
            assert db_ratio(rms(source_pcm), rms(output_pcm)) == pytest.approx(15.0, abs=0.8)
        else:
            assert window_rms(source_pcm, start_s=0.5, end_s=0.75) < 0.001
            assert window_rms(output_pcm, start_s=0.5, end_s=0.75) < 0.001
            assert difference_rms(source_pcm, output_pcm, start_s=0.08, end_s=0.32) > 0.01
        assert source.read_bytes() == original_bytes
    finally:
        editor.set_note(None)
        parent.close()


def _start_status_observer(editor) -> None:
    run_js(
        editor.web,
        f"""
        (() => {{
          const status = {STATUS};
          window.__saeObservedStatuses = [];
          const record = () => window.__saeObservedStatuses.push({{
            text: status.textContent || '',
            title: status.getAttribute('title') || '',
          }});
          record();
          new MutationObserver(record).observe(status, {{
            attributes: true, childList: true, characterData: true, subtree: true,
          }});
        }})()
        """,
    )


def _observed_processing_status(editor) -> dict[str, str]:
    statuses = wait_for_js(editor.web, "window.__saeObservedStatuses || []", timeout=1.0)
    matching = [status for status in statuses if status["text"].startswith("Processing with ffmpeg")]
    assert matching, statuses
    assert all(status == matching[0] for status in matching), matching
    return matching[0]


def _faster_with_observed_status(anki_mw, name: str, *, show_commands: bool) -> dict[str, str]:
    media_dir = Path(anki_mw.col.media.dir())
    generate_tone(media_dir / name, 2.0)
    _save_config_through_runtime_path({**_canonical_default_config(anki_mw), "show_ffmpeg_commands": show_commands})
    note = basic_audio_note(anki_mw, name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, name)
        wait_for_js_condition(editor.web, f"!!{STATUS}", lambda value: value is True)
        _start_status_observer(editor)
        click_and_wait_for_new_file(editor, note, media_dir, "faster", name)
        final = wait_for_js_condition(
            editor.web,
            f"({{text: {STATUS}.textContent, title: {STATUS}.title}})",
            lambda status: status["text"] == "Increased speed to x1.5.",
        )
        assert final["title"] == ""
        return _observed_processing_status(editor)
    finally:
        editor.set_note(None)
        parent.close()


def test_ffmpeg_command_status_respects_settings_flag(anki_mw) -> None:
    hidden = _faster_with_observed_status(anki_mw, "editor_hidden_command_source.wav", show_commands=False)
    assert " -i " not in hidden["text"]
    assert hidden["title"] == ""

    shown = _faster_with_observed_status(anki_mw, "editor_shown_command_source.wav", show_commands=True)
    assert " -i " in shown["text"]
    # C5: no ffmpeg binary, so the tooltip shows the engine's equivalent command line.
    assert shown["title"].startswith("ffmpeg ") and "editor_shown_command_source.wav" in shown["title"]
    assert shown["text"] == f"Processing with ffmpeg: {shown['title']}"
