"""What Batch's operations write, heard back from the files (F-BAT-01..04).

Ported from the original's e2e/test_browser_batch_operations_workflow.py; the last test is this version's own.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.browser_helpers import browser_dialog, choose, finish, press, run_batch, test_id
from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import basic_audio_note, sound_filename
from tests.e2e.helpers import generate_tone, generate_tone_silence_tone, trusted_pointer_to_selector
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_presets import preset
from tests.media_oracles import db_ratio, decode_mono_f32, difference_rms, probe_audio, window_rms


def made(anki_mw, note, source: Path) -> Path:
    name = sound_filename(anki_mw.col.get_note(note.id)["Front"])
    assert name != source.name
    return source.with_name(name)


def test_browser_batch_convert_writes_decodable_requested_codec(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "browser_batch_convert_source.wav"
    generate_tone(source, 0.8)
    note = basic_audio_note(anki_mw, source.name)
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "convert")
        choose(dialog, "batch-output-format", "mp3")
        trusted_pointer_to_selector(dialog, test_id("batch-start"), click=True)
        finish(dialog)
    generated = made(anki_mw, note, source)
    assert generated.suffix == ".mp3" and probe_audio(ffmpeg_tool("ffprobe"), generated).codec == "mp3"


def test_browser_batch_remove_pauses_shortens_decoded_tone_silence_tone(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "browser_batch_remove_pauses_source.wav"
    generate_tone_silence_tone(source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, pause_silencedetect_preprocess_denoise=False)
    with browser_dialog(anki_mw, note) as dialog:
        run_batch(dialog, "remove_pauses")
    ffprobe = ffmpeg_tool("ffprobe")
    before = probe_audio(ffprobe, source).duration_s
    assert 0.7 < probe_audio(ffprobe, made(anki_mw, note, source)).duration_s < before - 0.2


def test_browser_batch_standard_denoise_changes_decoded_noisy_pcm(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_denoise_source.ogg")  # recorded with room noise
    ffmpeg = ffmpeg_tool("ffmpeg")
    note = basic_audio_note(anki_mw, source.name)
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "denoise")
        press(dialog, "batch-denoise-algorithm-standard")
        press(dialog, "batch-start")
        finish(dialog)
    before, after = decode_mono_f32(ffmpeg, source), decode_mono_f32(ffmpeg, made(anki_mw, note, source))
    assert difference_rms(before, after, start_s=0.1, end_s=0.9) > 0.001


def test_browser_batch_graph_appends_real_svg_to_selected_target_field(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_graph_source.ogg")
    note = basic_audio_note(anki_mw, source.name)
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-target-field", "Back")
        run_batch(dialog, "graph")
    persisted = anki_mw.col.get_note(note.id)
    assert sound_filename(persisted["Front"]) == source.name
    svg_name = persisted["Back"].split('src="', 1)[1].split('"', 1)[0]
    assert svg_name.startswith("browser_batch_graph_source__aqe_viz_") and svg_name.endswith(".svg")
    assert source.with_name(svg_name).read_text(encoding="utf-8").startswith("<svg")


def test_browser_batch_default_preset_changes_decoded_audio_semantics(anki_mw) -> None:
    speech = real_clip(anki_mw, name="browser_batch_preset_speech.ogg")
    source = speech.with_name("browser_batch_preset_source.wav")
    ffmpeg, ffprobe = ffmpeg_tool("ffmpeg"), ffmpeg_tool("ffprobe")
    silence = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=0.45"]
    joined = ["-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]", "-map", "[out]"]
    command = [ffmpeg, "-y", "-i", speech, *silence, "-i", speech, *joined, source]
    subprocess.run(command, check=True, capture_output=True)
    note = basic_audio_note(anki_mw, source.name)
    with browser_dialog(anki_mw, note) as dialog:
        run_batch(dialog, "preset")
    generated = made(anki_mw, note, source)
    before = probe_audio(ffprobe, source).duration_s
    assert 0.4 < probe_audio(ffprobe, generated).duration_s < before - 0.2
    quiet = window_rms(decode_mono_f32(ffmpeg, source), start_s=0.05, end_s=0.15)
    assert db_ratio(quiet, window_rms(decode_mono_f32(ffmpeg, generated), start_s=0.05, end_s=0.15)) >= 10.0


def test_a_preset_with_a_graph_fills_both_its_target_fields(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_preset_both.ogg")
    quick, both = preset("Quick", ("faster", {"speed_step": 2.0})), preset("Both", ("faster", {}), graph=True)
    configure(anki_mw, audio_processing_presets=[quick, both])
    note = basic_audio_note(anki_mw, source.name)
    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "preset")
        choose(dialog, "batch-preset", "both")
        choose(dialog, "batch-audio-target-field", "Back")
        choose(dialog, "batch-graph-target-field", "Back")
        press(dialog, "batch-start")
        press(dialog, "batch-warning-replace")  # the note has words there (SPEC C53)
        lines = finish(dialog)
    persisted = anki_mw.col.get_note(note.id)
    assert sound_filename(persisted["Front"]) == source.name
    audio = sound_filename(persisted["Back"])
    assert audio.startswith("browser_batch_preset_both__aqe_") and "<br><img src=" in persisted["Back"]
    assert lines[1].endswith(": ran preset Both")
