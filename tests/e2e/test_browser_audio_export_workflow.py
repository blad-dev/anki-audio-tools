"""Export from the browser: the files it writes, and that the notes stay as they were (F-EXP).

Ported from the original's e2e/test_browser_audio_export_workflow.py; the last test is this version's own.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QFileDialog

from tests.e2e.browser_helpers import EXPORT, browser_dialog, finish, press, test_id
from tests.e2e.conftest import ffmpeg_tool, import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import basic_audio_note
from tests.e2e.helpers import generate_tone, wait_for_condition, wait_for_js_condition
from tests.media_oracles import decode_mono_f32, probe_audio, window_rms


@contextmanager
def export_dialog(anki_mw, monkeypatch, note, output: Path, *, silence: float | None = None) -> Iterator[Any]:
    """The Export dialog with ``output`` chosen as its destination; a combined MP3 if ``silence`` is given."""
    mode = "zip" if silence is None else "combined_mp3"
    asked: list[tuple[str, str]] = []

    def save_dialog(_parent, _title, name, filter_text):
        asked.append((Path(name).suffix, filter_text))
        return str(output.with_suffix("")), ""  # as typed, without the extension

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_dialog)
    with browser_dialog(anki_mw, note, action=EXPORT, ready="audio-export-controls") as dialog:
        press(dialog, f"audio-export-mode-{mode}")
        if silence is not None:
            field = f"document.querySelector('{test_id('audio-export-silence')}')"
            change = f"({field}.value = '{silence}', {field}.dispatchEvent(new Event('input', {{bubbles: true}})))"
            wait_for_js_condition(dialog, change, bool, timeout=5.0)
        press(dialog, "audio-export-choose-destination")
        shown = f"document.querySelector('{test_id('audio-export-destination')}').value"
        wait_for_js_condition(dialog, shown, lambda value: value == str(output), timeout=5.0)
        extension = output.suffix
        assert asked == [(extension, {".zip": "Zip archives (*.zip)", ".mp3": "MP3 audio (*.mp3)"}[extension])]
        yield dialog


def run_export(anki_mw, monkeypatch, note, output: Path, *, normalize: bool = False, silence: float | None = None):
    before = anki_mw.col.get_note(note.id).fields
    with export_dialog(anki_mw, monkeypatch, note, output, silence=silence) as dialog:
        if normalize:
            press(dialog, "audio-export-normalize-volume")
        press(dialog, "batch-start")
        lines = finish(dialog)
    assert lines[-1].startswith("Audio export completed.") and output.is_file(), lines
    assert anki_mw.col.get_note(note.id).fields == before
    assert list(output.parent.glob(".snappy*")) == []


def tones(anki_mw, *names: str) -> tuple[str, ...]:
    for name in names:
        generate_tone(Path(anki_mw.col.media.dir()) / name, 0.4)
    return names


def assert_mp3(path: Path, seconds: float, tolerance: float = 0.08) -> None:
    probe = probe_audio(ffmpeg_tool("ffprobe"), path)
    assert (probe.codec, probe.duration_s) == ("mp3", pytest.approx(seconds, abs=tolerance))


def test_browser_audio_export_zip_leaves_note_fields_unchanged(anki_mw, monkeypatch, tmp_path: Path) -> None:
    names = tones(anki_mw, "browser_export_zip_source_1.mp3", "browser_export_zip_source_2.mp3")
    note = basic_audio_note(anki_mw, *names)
    output = tmp_path / "cards.zip"
    run_export(anki_mw, monkeypatch, note, output)
    with zipfile.ZipFile(output) as archive:
        entries = [f"{i:04d}__note-{note.id}__Front__{i:03d}__{name}" for i, name in enumerate(names, start=1)]
        assert archive.namelist() == entries
        for entry in entries:
            assert_mp3(Path(archive.extract(entry, tmp_path / "decoded")), 0.4)


def test_browser_audio_export_combined_mp3_leaves_note_fields_unchanged(anki_mw, monkeypatch, tmp_path: Path) -> None:
    note = basic_audio_note(anki_mw, *tones(anki_mw, "browser_export_source_1.mp3", "browser_export_source_2.mp3"))
    output = tmp_path / "cards.mp3"
    run_export(anki_mw, monkeypatch, note, output, silence=0.2)
    assert_mp3(output, 1.0, 0.12)
    samples = decode_mono_f32(ffmpeg_tool("ffmpeg"), output)
    first = window_rms(samples, start_s=0.08, end_s=0.32)
    silence = window_rms(samples, start_s=0.44, end_s=0.56)
    second = window_rms(samples, start_s=0.68, end_s=0.92)
    assert silence < min(first, second) * 0.08


def test_browser_audio_export_normalized_zip_writes_mp3_entries_and_leaves_note_fields_unchanged(
    anki_mw, monkeypatch, tmp_path: Path
) -> None:
    note = basic_audio_note(anki_mw, *tones(anki_mw, "browser_export_normalized_zip_source.wav"))
    output = tmp_path / "normalized-cards.zip"
    run_export(anki_mw, monkeypatch, note, output, normalize=True)
    with zipfile.ZipFile(output) as archive:
        entry = f"0001__note-{note.id}__Front__001__browser_export_normalized_zip_source.mp3"
        assert archive.namelist() == [entry]
        made = Path(archive.extract(entry, tmp_path / "decoded"))
    assert_mp3(made, 0.4)
    assert window_rms(decode_mono_f32(ffmpeg_tool("ffmpeg"), made), start_s=0.05, end_s=0.35) > 0.01


def test_browser_audio_export_normalized_combined_mp3_leaves_note_fields_unchanged(
    anki_mw, monkeypatch, tmp_path: Path
) -> None:
    note = basic_audio_note(anki_mw, *tones(anki_mw, "browser_export_normalized_mp3_source.mp3"))
    output = tmp_path / "normalized-cards.mp3"
    run_export(anki_mw, monkeypatch, note, output, normalize=True, silence=0)
    assert_mp3(output, 0.4)
    assert window_rms(decode_mono_f32(ffmpeg_tool("ffmpeg"), output), start_s=0.05, end_s=0.35) > 0.01


def test_closing_the_window_stops_the_export_and_leaves_no_file(anki_mw, monkeypatch, tmp_path: Path) -> None:
    media = Path(anki_mw.col.media.dir())
    clip = real_clip(anki_mw, name="export_real.ogg").read_bytes()
    names = [f"export_real_{i}.ogg" for i in range(150)]
    for name in names:
        (media / name).write_bytes(clip)
    note = basic_audio_note(anki_mw, *names)
    output = tmp_path / "long.mp3"
    with export_dialog(anki_mw, monkeypatch, note, output, silence=1.0) as dialog:
        press(dialog, "batch-start")
        controller = dialog.controller
        wait_for_condition(lambda: len(controller.lines) > 3, timeout=10.0, message="the export did not start")
        dialog.close()
        wait_for_condition(lambda: controller.finished, timeout=5.0, message="the export did not stop")
    assert controller.lines[-1].startswith("Audio export canceled after ")
    assert list(tmp_path.iterdir()) == []


def test_the_extension_is_added_without_overwriting_another_export(monkeypatch, tmp_path: Path) -> None:
    ask = import_runtime_addon_module(".export_dialog").ask_destination
    taken = tmp_path / "Deck 1.2.zip"
    taken.write_bytes(b"another export")
    typed, offered = [str(tmp_path / "Deck 1.2"), str(taken)], []

    def save_dialog(_parent, _title, name, _filter):
        offered.append(name)
        return typed[len(offered) - 1], ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_dialog)
    # Asked once more, with the whole name: that window asks whether to overwrite the file.
    assert ask(None, "zip") == str(taken)
    assert offered[1:] == [str(taken)]
    offered.clear()
    typed[0] = str(tmp_path / "Deck 1.3")
    assert ask(None, "zip") == str(tmp_path / "Deck 1.3.zip")
    typed[0], offered[:] = str(tmp_path / "other.mp3"), []
    assert ask(None, "zip") == str(tmp_path / "other.zip")
