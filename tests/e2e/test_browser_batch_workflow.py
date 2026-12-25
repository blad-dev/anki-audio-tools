"""Batch operations from the Browse window (F-BAT, F-ENT-05).

Ported from the original's e2e/test_browser_batch_workflow.py; the tests after the cancel test are this version's own.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from tests.e2e.browser_helpers import (
    BATCH,
    browser_dialog,
    choose,
    close_browser,
    finish,
    open_browser,
    press,
    run_batch,
    test_id,
    trigger_cards_menu,
)
from tests.e2e.conftest import ffmpeg_tool, import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import basic_audio_note, sound_filename, type_into_field
from tests.e2e.helpers import generate_tone, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.media_oracles import db_ratio, decode_mono_f32, probe_audio, rms


def front(anki_mw, note) -> str:
    return sound_filename(anki_mw.col.get_note(note.id)["Front"])


@pytest.mark.parametrize("operation", ["faster", "slower", "volume_up", "volume_down"])
def test_browser_batch_simple_transforms_change_decoded_audio_semantics(anki_mw, operation: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"browser_batch_{operation}_source.wav"
    generate_tone(source, 1.2)
    original = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    ffmpeg, ffprobe = ffmpeg_tool("ffmpeg"), ffmpeg_tool("ffprobe")

    with browser_dialog(anki_mw, note) as dialog:
        run_batch(dialog, operation)

    generated = media_dir / front(anki_mw, note)
    assert generated.name != source.name
    before, after = probe_audio(ffprobe, source).duration_s, probe_audio(ffprobe, generated).duration_s
    louder = db_ratio(rms(decode_mono_f32(ffmpeg, source)), rms(decode_mono_f32(ffmpeg, generated)))
    assert {
        "faster": after < before * 0.9,
        "slower": after > before * 1.1,
        "volume_up": louder >= 2.5,
        "volume_down": louder <= -2.5,
    }[operation]
    assert source.read_bytes() == original


def test_browser_batch_reduce_size_renders_smaller_mp3_from_selected_row(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "browser_batch_size_reduce_source.mp3"
    generate_tone(source, 2.0, "-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000", "-ac", "2")
    original = source.read_bytes()
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, size_reduction_mode="normal")

    with browser_dialog(anki_mw, note) as dialog:
        choose(dialog, "batch-operation", "reduce_size")
        press(dialog, "batch-size-reduction-mode-aggressive")
        checked = f"document.querySelector('{test_id('batch-size-reduction-mode-aggressive')}').ariaChecked"
        wait_for_js_condition(dialog, checked, lambda value: value == "true", timeout=5.0)
        press(dialog, "batch-start")
        finish(dialog)

    generated = media_dir / front(anki_mw, note)
    assert generated.name != source.name and generated.suffix == ".mp3"
    assert generated.stat().st_size < len(original)
    assert source.read_bytes() == original


def test_browser_batch_multi_note_partial_failure_keeps_missing_media_unchanged(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_partial_valid.ogg")
    missing_name = "browser_batch_intentionally_missing.wav"
    valid, missing = basic_audio_note(anki_mw, source.name), basic_audio_note(anki_mw, missing_name)

    with browser_dialog(anki_mw, valid, missing) as dialog:
        lines = run_batch(dialog, "faster")
        failures = f"document.querySelector('{test_id('batch-progress-status')}').dataset.failures"
        wait_for_js_condition(dialog, failures, lambda value: value == "1", timeout=5.0)

    assert front(anki_mw, valid) != source.name and front(anki_mw, missing) == missing_name
    assert lines[-1] == "Completed: 2/2 notes processed, 1 written, 0 skipped, 1 failures."


def test_browser_batch_multi_field_note_changes_only_selected_source_field(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_multifield_front.ogg")
    other = real_clip(anki_mw, name="browser_batch_multifield_back.ogg")
    note = basic_audio_note(anki_mw, source.name)
    note["Back"] = f"[sound:{other.name}]"
    anki_mw.col.update_note(note)

    with browser_dialog(anki_mw, note) as dialog:
        run_batch(dialog, "faster")

    assert front(anki_mw, note) != source.name
    assert anki_mw.col.get_note(note.id)["Back"] == f"[sound:{other.name}]"


@pytest.fixture
def held(monkeypatch):
    """Each run works on one note at a time, and waits at its first until ``held.release`` is set; ``held.notes`` lists
    the notes begun."""
    batch = import_runtime_addon_module(".batch")
    process = batch.process_note

    class Held:
        started, release = threading.Event(), threading.Event()
        notes: list[int] = []  # noqa: RUF012 (one test's)

    def process_note(note_id, *args):
        Held.notes.append(int(note_id))
        Held.started.set()
        assert Held.release.wait(20.0)
        return process(note_id, *args)

    monkeypatch.setattr(batch, "process_note", process_note)
    monkeypatch.setattr(import_runtime_addon_module(".runtime"), "background_workers", lambda: 1)
    yield Held
    Held.release.set()


def test_browser_batch_cancel_stops_before_the_next_selected_note(anki_mw, held) -> None:
    sources = [real_clip(anki_mw, name=f"browser_batch_cancel_{index}.ogg") for index in range(2)]
    notes = [basic_audio_note(anki_mw, source.name) for source in sources]

    with browser_dialog(anki_mw, *notes) as dialog:
        choose(dialog, "batch-operation", "faster")
        press(dialog, "batch-start")
        wait_for_condition(held.started.is_set, timeout=10.0, message="the run did not reach its first note")
        press(dialog, "batch-cancel")
        wait_for_condition(dialog.controller.canceled, timeout=5.0, message="Cancel did not arrive")
        held.release.set()
        lines = finish(dialog)

    assert [note.id for note, source in zip(notes, sources, strict=True) if front(anki_mw, note) != source.name] == (
        held.notes
    )
    assert len(held.notes) == 1
    assert "Cancel requested; stopping after the current note." in lines
    assert lines[-1] == "Canceled: 1/2 notes processed, 1 written, 0 skipped, 0 failures."


def test_batch_works_on_as_many_files_at_once_as_settings_says(anki_mw, monkeypatch) -> None:
    batch, client = import_runtime_addon_module(".batch_dialog"), import_runtime_addon_module(".runtime").client()
    run, workers = batch.run, []

    def noted_run(*args, **options):
        workers.append((options["workers"], client._env["SNAPPY_BACKGROUND_WORKERS"]))
        return run(*args, **options)

    monkeypatch.setattr(batch, "run", noted_run)
    notes = [basic_audio_note(anki_mw, real_clip(anki_mw, name=f"browser_batch_many_{i}.ogg").name) for i in range(3)]
    for chosen in (2, 1):
        configure(anki_mw, batch_files_at_once=chosen)
        with browser_dialog(anki_mw, *notes) as dialog:
            choose(dialog, "batch-operation", "faster")
            press(dialog, "batch-start")
            assert finish(dialog)[-1].startswith("Completed: 3/3 notes processed, 3 written")
    assert workers == [(2, "2"), (1, "1")]


def test_closing_the_window_stops_the_run_and_the_next_one_starts_afresh(anki_mw, held) -> None:
    notes = [basic_audio_note(anki_mw, real_clip(anki_mw, name=f"browser_batch_close_{i}.ogg").name) for i in range(2)]
    with browser_dialog(anki_mw, *notes) as dialog:
        controller = dialog.controller
        choose(dialog, "batch-operation", "faster")
        press(dialog, "batch-start")
        wait_for_condition(held.started.is_set, timeout=10.0, message="the run did not reach its first note")
        dialog.reject()
        held.release.set()
        wait_for_condition(lambda: controller.finished, timeout=20.0, message="the run did not stop")
        assert len(held.notes) == 1

        trigger_cards_menu(dialog.browser, BATCH)
        wait_for_condition(lambda: dialog.controller not in (None, controller), timeout=10.0, message="no new view")
        state = """[document.querySelector('pre').textContent, document.querySelector('progress').value,
          document.querySelector('[data-testid="batch-start"]').disabled]"""
        wait_for_js_condition(dialog, state, lambda value: value == ["", 0, False], timeout=5.0)


def test_one_undo_takes_back_a_run_longer_than_ankis_undo_queue(anki_mw) -> None:
    source = real_clip(anki_mw, name="browser_batch_undo.ogg")
    notes = [basic_audio_note(anki_mw, source.name) for _ in range(35)]
    with browser_dialog(anki_mw, *notes) as dialog:
        lines = run_batch(dialog, "volume_up")
        assert lines[-1] == "Completed: 35/35 notes processed, 35 written, 0 skipped, 0 failures."
        assert "Batch" in anki_mw.form.actionUndo.text() or "batch" in anki_mw.form.actionUndo.text()
    assert all(front(anki_mw, note) != source.name for note in notes)
    anki_mw.col.undo()
    assert all(front(anki_mw, note) == source.name for note in notes)


def test_what_is_typed_in_the_browsers_editor_is_saved_before_the_window_opens(anki_mw) -> None:
    note = basic_audio_note(anki_mw, real_clip(anki_mw, name="browser_batch_typed.ogg").name)
    browser = open_browser(anki_mw, (note,))
    try:
        wait_for_condition(lambda: browser.editor.note is not None, timeout=10.0, message="no note in the editor")
        type_into_field(browser.editor, "typed just now", 1)
        opened = []
        host = import_runtime_addon_module(".dialog_host").host()
        trigger_cards_menu(browser, BATCH)

        def shown() -> bool:
            opened[:] = [w for w in QApplication.topLevelWidgets() if type(w).__name__ == "HostDialog" and w.in_use]
            return bool(opened)

        wait_for_condition(shown, timeout=10.0, message="the window did not open")
        # Anki writes it in the background; a run starts after that, as both take the collection in turn.
        wait_for_condition(
            lambda: anki_mw.col.get_note(note.id)["Back"] == "typed just now", timeout=5.0, message="it was not saved"
        )
        opened[0].reject()
        wait_for_condition(host.is_ready, timeout=10.0, message="the window did not close")
    finally:
        close_browser(browser)


def test_a_browser_closed_before_its_editor_is_ready_opens_nothing(anki_mw) -> None:
    web = SimpleNamespace(evalWithCallback=lambda _js, callback: callback(False))  # its page is still loading
    browser = SimpleNamespace(editor=SimpleNamespace(web=web))
    opened: list[object] = []
    import_runtime_addon_module(".browser_menu")._after_saving(browser, opened.append)
    browser.editor.web = None  # as Anki leaves the editor of a closed browser
    QTest.qWait(300)  # an error in the timer fails the test
    assert opened == []


def test_the_window_blocks_the_others_and_offers_every_note_types_fields(anki_mw) -> None:
    note = basic_audio_note(anki_mw, real_clip(anki_mw, name="browser_batch_fields.ogg").name)
    cloze = anki_mw.col.new_note(anki_mw.col.models.by_name("Cloze"))
    cloze["Text"] = "{{c1::x}}"
    anki_mw.col.add_note(cloze, anki_mw.col.decks.id("Default"))
    with browser_dialog(anki_mw, note, cloze) as dialog:
        assert dialog.windowModality() == Qt.WindowModality.ApplicationModal
        assert dialog.windowTitle() == "Run Audio Batch Operation"
        assert dialog.width() >= 680 and dialog.height() >= 520
        options = f"[...document.querySelector('{test_id('batch-source-field')}').options].map((o) => o.text)"
        wait_for_js_condition(
            dialog,
            options,
            lambda value: value == ["Basic / Front", "Basic / Back", "Cloze / Text", "Cloze / Back Extra"],
            timeout=5.0,
        )
        run_js(dialog, "document.querySelector('.sae-actions').previousElementSibling.click()")  # Copy Log
        press(dialog, "batch-start")  # graph into the source field, the original's first choice
        lines = finish(dialog)
        assert lines[1].startswith(f"WROTE note {note.id} (") and lines[2].startswith(f"SKIP note {cloze.id}: missing")
        run_js(dialog, "document.querySelector('footer .sae-button').click()")
        wait_for_condition(
            lambda: QApplication.clipboard().text() == "\n".join(lines), timeout=5.0, message="the log was not copied"
        )


@pytest.mark.allow_error_log("the run did not start")
def test_a_run_that_cannot_start_says_so_and_can_be_tried_again(anki_mw, monkeypatch) -> None:
    """Without room for its files, for example. It stayed at "Starting...", and only the title bar closed the window."""
    generate_tone(Path(anki_mw.col.media.dir()) / "batch_no_room.wav", 0.4)
    runtime = import_runtime_addon_module(".runtime")
    folder = runtime.output_dir()
    folder.rmdir()  # the system cleans its temporary folder up
    assert runtime.output_dir().is_dir()

    def full(_config: object) -> None:
        raise OSError(28, "No space left on device")

    with browser_dialog(anki_mw, basic_audio_note(anki_mw, "batch_no_room.wav")) as dialog:
        choose(dialog, "batch-operation", "faster")
        choose(dialog, "batch-source-field", "Front")
        monkeypatch.setattr(runtime, "batch_tools", full)
        press(dialog, "batch-start")
        wait_for_js_condition(
            dialog,
            "document.querySelector('[data-testid=run-status]').textContent",
            lambda text: "No space left" in text,
        )
        wait_for_js_condition(
            dialog, "document.querySelector('[data-testid=batch-start]').disabled", lambda off: not off
        )


FASTER_PRESET = {
    "id": "fast",
    "name": "Fast",
    "steps": [{"id": "s1", "operation": "faster", "parameters": {"speed_step": 1.5}}],
    "graph": {"enabled": False, "parameters": {}},
}
WARNING = "document.querySelector('[data-testid=\"batch-warning\"]')?.textContent ?? ''"
POINTED = """(() => { const box = document.querySelector('[data-testid="batch-warn-before-replacing"]');
  const place = box?.getBoundingClientRect();
  return box ? [box.checked, box.closest('label').classList.contains('sae-pointed'), document.activeElement === box,
    place.top > 0 && place.bottom < innerHeight] : null; })()"""


def notes_with_words(anki_mw, *words: str) -> list:
    notes = []
    for index, word in enumerate(words):
        note = basic_audio_note(anki_mw, real_clip(anki_mw, name=f"browser_batch_words_{index}.ogg").name)
        note["Back"] = word
        anki_mw.col.update_note(note)
        notes.append(note)
    config = import_runtime_addon_module(".runtime").config()
    graph = config["audio_processing_presets"][0]["graph"]["parameters"]
    preset = {**FASTER_PRESET, "graph": {"enabled": False, "parameters": graph}}
    configure(anki_mw, audio_processing_presets=[preset])
    return notes


def backs(anki_mw, notes) -> list[str]:
    return [anki_mw.col.get_note(note.id)["Back"] for note in notes]


def ask_for_back(dialog) -> None:
    choose(dialog, "batch-operation", "preset")
    choose(dialog, "batch-audio-target-field", "Back")
    press(dialog, "batch-start")


def test_a_run_that_replaces_words_waits_for_a_yes(anki_mw) -> None:
    """SPEC C53."""
    notes = notes_with_words(anki_mw, "", "der <b>Vertrag</b>", "die Tasse")
    with browser_dialog(anki_mw, *notes) as dialog:
        ask_for_back(dialog)
        text = wait_for_js_condition(dialog, WARNING, bool, timeout=10.0)
        assert "“Back”" in text and "2 of 3" in text and "der Vertrag" in text
        assert backs(anki_mw, notes) == ["", "der <b>Vertrag</b>", "die Tasse"]
        press(dialog, "batch-warning-cancel")
        wait_for_js_condition(dialog, WARNING, lambda shown: shown == "", timeout=5.0)
        press(dialog, "batch-start")
        press(dialog, "batch-warning-replace")
        assert finish(dialog)[-1].startswith("Completed: 3/3 notes processed, 3 written")
    for back, word in zip(backs(anki_mw, notes), ("", "Vertrag", "Tasse"), strict=True):
        assert sound_filename(back).startswith("browser_batch_words_")
        assert not word or word not in back


def test_the_warning_still_works_when_cancel_was_pressed_as_it_came(anki_mw, monkeypatch) -> None:
    notes = notes_with_words(anki_mw, "der Vertrag")
    run = import_runtime_addon_module(".batch_dialog").BatchController
    asks = run.asks

    def just_canceled(self, result) -> bool:
        monkeypatch.setattr(run, "asks", asks)
        self._cancel()
        return asks(self, result)

    monkeypatch.setattr(run, "asks", just_canceled)
    with browser_dialog(anki_mw, *notes) as dialog:
        ask_for_back(dialog)
        press(dialog, "batch-warning-replace")
        assert finish(dialog)[-1].startswith("Completed: 1/1 notes processed, 1 written")


def test_a_run_that_replaces_nothing_starts_at_once(anki_mw) -> None:
    notes = notes_with_words(anki_mw, "", "<br>")
    with browser_dialog(anki_mw, *notes) as dialog:
        ask_for_back(dialog)
        assert finish(dialog)[-1].startswith("Completed: 2/2 notes processed, 2 written")


def test_the_warning_is_turned_off_and_settings_shows_where(anki_mw) -> None:
    runtime, settings = import_runtime_addon_module(".runtime"), import_runtime_addon_module(".settings_dialog")
    notes = notes_with_words(anki_mw, "der Vertrag")
    with browser_dialog(anki_mw, *notes) as dialog:
        ask_for_back(dialog)
        press(dialog, "batch-warning-off")
        wait_for_condition(lambda: settings._open is not None, timeout=10.0, message="Settings did not open")
        window = settings._open[0]
        wait_for_js_condition(window, POINTED, lambda state: state == [False, True, True, True], timeout=15.0)
        assert runtime.config()["batch_warn_before_replacing"] is False
        assert QApplication.activeModalWidget() is window  # it is not frozen under the Batch window
        wait_for_js_condition(window, POINTED, lambda state: state[1] is False, timeout=10.0)
        press(window, "settings-cancel", closed=lambda: settings._open is None)
        wait_for_condition(lambda: settings._open is None, timeout=10.0, message="Settings did not close")

        assert backs(anki_mw, notes) == ["der Vertrag"]  # still waiting
        assert QApplication.activeModalWidget() is dialog
        assert wait_for_js_condition(dialog, WARNING, bool, timeout=5.0)
        press(dialog, "batch-warning-replace")
        finish(dialog)
    with browser_dialog(anki_mw, *notes) as dialog:
        ask_for_back(dialog)
        assert finish(dialog)[-1].startswith("Completed: 1/1 notes processed, 1 written")


def test_settings_that_is_open_keeps_its_changes_when_the_warning_is_turned_off(anki_mw) -> None:
    runtime, settings = import_runtime_addon_module(".runtime"), import_runtime_addon_module(".settings_dialog")
    notes = notes_with_words(anki_mw, "der Vertrag")
    window = settings.open_settings()
    size = test_id("editor-history-size")
    try:
        wait_for_js_condition(window, f"Boolean(document.querySelector('{size}'))", bool, timeout=15.0)
        run_js(
            window,
            f"""(() => {{ const node = document.querySelector('{size}'); node.value = '7';
              node.dispatchEvent(new Event('input', {{ bubbles: true }})); }})()""",
        )
        wait_for_condition(lambda: settings._open[1].unsaved, timeout=5.0, message="the change was not noticed")
        with browser_dialog(anki_mw, *notes) as dialog:
            ask_for_back(dialog)
            press(dialog, "batch-warning-off")
            wait_for_js_condition(window, POINTED, lambda state: state[:2] == [False, True], timeout=15.0)
            press(window, "settings-save")
            wait_for_condition(lambda: settings._open is None, timeout=10.0, message="Settings did not close")
        saved = runtime.config()
        assert (saved["editor_history_size"], saved["batch_warn_before_replacing"]) == (7, False)
    finally:
        if settings._open is not None:
            settings._open[1].unsaved = False
            window.close()
