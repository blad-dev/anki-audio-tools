"""Triggers in real Anki: a saved edit and an added note (F-TRG).

Ported from the original's e2e/test_trigger_action_workflows.py; the last test is this version's own. The scenario
that makes its rule in the Settings window is in test_settings_presets_and_triggers.py.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PyQt6 import sip
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, real_clip, shift_drag
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    type_into_field,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_presets import preset


def rule(anki_mw, name: str, event: str, **does: Any) -> dict[str, Any]:
    notetype = anki_mw.col.models.by_name("Basic")
    return {
        "id": name,
        "name": name,
        "enabled": True,
        "event": event,
        "note_type": {"id": int(notetype["id"]), "name": "Basic"},
        "source_field": "Front",
        "action_type": "operation",
        "operation": None,
        "preset_id": None,
        "target_field": None,
        "parameters": {},
        **does,
    }


def convert(anki_mw, event: str) -> dict[str, Any]:
    return rule(anki_mw, f"e2e-{event}-convert", event, operation="convert", parameters={"target_format": "mp3"})


def newest(media: Path, source: Path) -> str:
    """The last file made of ``source``. There may be one more: Anki's page stores a note soon after it shows it, and on
    a slow Mac the rule had worked on the old sound before the click."""
    return max(file.name for file in media.glob(f"{source.stem}_*"))  # the names have the time in them


def state_entry(_anki_mw, note_id: int, rule_id: str) -> dict[str, Any]:
    """Read from the lines that the jobs add. Not with State: it clears them away, under the job that writes one.
    In user_files: Anki deletes everything else when it updates the add-on, and the rules began anew."""
    folder = import_runtime_addon_module(".runtime").USER_FILES / import_runtime_addon_module(".triggers").FOLDER
    entries: dict[str, Any] = {}
    for path in folder.glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
            if line.endswith("\n"):
                key, entry = json.loads(line)
                entries[key] = entry
    return entries.get(json.dumps([note_id, rule_id, "Front"], separators=(",", ":")), {})


def converted(anki_mw, note_id: int, previous: str) -> str:
    """Wait for the trigger's file; its name."""
    media = Path(anki_mw.col.media.dir())

    def updated() -> bool:
        name = sound_filename(anki_mw.col.get_note(note_id)["Front"])
        return name != previous and name.endswith(".mp3") and (media / name).is_file()

    wait_for_condition(updated, timeout=30.0, message="the trigger did not convert the note's audio")
    return sound_filename(anki_mw.col.get_note(note_id)["Front"])


def add_note_in_add_window(anki_mw, audio: str, first: Callable[[Any], None] = lambda _editor: None) -> int:
    from aqt.addcards import AddCards

    window = AddCards(anki_mw)
    try:
        note = anki_mw.col.new_note(anki_mw.col.models.by_name("Basic"))
        note["Front"] = f"Prompt [sound:{audio}]"
        note["Back"] = "Back"
        window.set_note(note, anki_mw.col.decks.id("Default"))
        web = window.editor.web
        wait_for_js_condition(web, 'typeof saveNow === "function"', lambda ready: ready is True, timeout=10.0)
        first(window.editor)
        window.addButton.click()
        wait_for_condition(lambda: window._last_added_note is not None, timeout=10.0, message="no note was added")
        wait_for_condition(
            lambda: (
                not any(type(w).__name__ == "CustomLabel" and w.isVisible() for w in QApplication.topLevelWidgets())
            ),
            timeout=5.0,
            message="Anki's tooltip did not close",
        )
        return int(window._last_added_note.id)
    finally:
        window.close()  # it asks its page first
        wait_for_condition(
            lambda: sip.isdeleted(window) or not window.isVisible(),
            timeout=10.0,
            message="the Add window did not close",
        )


def test_editor_edit_trigger_converts_once_across_later_text_edits(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "trigger_edit_convert_source.wav"
    generate_tone(source, 0.5)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "edit")])
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        editor.note["Back"] = "First text edit"
        editor._save_current_note()
        made = converted(anki_mw, int(note.id), source.name)
        wait_for_condition(
            lambda: state_entry(anki_mw, int(note.id), "e2e-edit-convert").get("status") == "succeeded",
            timeout=10.0,
            message="the trigger did not remember what it did",
        )
        first = state_entry(anki_mw, int(note.id), "e2e-edit-convert")
        assert first["last_handled_field_filename"] == made

        editor.set_note(anki_mw.col.get_note(note.id), hide=False, focusTo=1)
        editor.note["Back"] = "Second text edit"
        editor._save_current_note()
        wait_for_condition(
            lambda: anki_mw.col.get_note(note.id)["Back"] == "Second text edit", timeout=10.0, message="not saved"
        )
        QTest.qWait(750)
        assert sound_filename(anki_mw.col.get_note(note.id)["Front"]) == made
        assert state_entry(anki_mw, int(note.id), "e2e-edit-convert") == first
    finally:
        editor.set_note(None)
        parent.close()


def test_the_rule_runs_for_the_note_that_was_edited_not_for_the_next_one(anki_mw) -> None:
    """Anki saves in the background, and shows the next note before it is done."""
    sources = [Path(anki_mw.col.media.dir()) / f"trigger_moved_on_{name}.wav" for name in ("edited", "next")]
    for source in sources:
        generate_tone(source, 0.5)
    edited, following = (basic_audio_note(anki_mw, source.name) for source in sources)
    QTest.qWait(1100)  # Anki notes the time of a change in seconds
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "edit")])
    editor, parent = open_editor(anki_mw, anki_mw.col.get_note(edited.id))
    try:
        type_into_field(editor, "typed", 1)
        editor.call_after_note_saved(lambda: editor.set_note(anki_mw.col.get_note(following.id)))
        converted(anki_mw, int(edited.id), sources[0].name)
        QTest.qWait(750)
        assert anki_mw.col.get_note(following.id)["Front"] == f"Prompt [sound:{sources[1].name}]"
    finally:
        editor.set_note(None)
        parent.close()


def test_a_rule_leaves_the_toolbars_results_alone_and_undo_goes_back(anki_mw) -> None:
    """After Volume + the rule made the clip faster once more, and Undo was empty (owner, 2026-12-25)."""
    media = Path(anki_mw.col.media.dir())
    source = media / "trigger-toolbar.wav"
    generate_tone(source, 0.5)
    faster = rule(anki_mw, "e2e-faster", "edit", operation="faster", parameters={"speed_step": 1.5})
    configure(anki_mw, audio_trigger_rules=[faster])
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)

    def stays(name: str) -> None:
        wait_for_condition(
            lambda: sound_filename(anki_mw.col.get_note(note.id)["Front"]) == name, message="the toolbar's file"
        )
        QTest.qWait(1500)
        assert sound_filename(anki_mw.col.get_note(note.id)["Front"]) == name
        assert newest(media, source) == louder, "the rule made a file"

    try:
        wait_for_single_controls(editor, source.name)
        louder = click_and_wait_for_new_file(editor, editor.note, media, "volume-up", source.name)
        stays(louder)
        type_into_field(editor, "typed", 1, leave=True)
        wait_for_condition(lambda: "typed" in anki_mw.col.get_note(note.id)["Back"], message="the text was not saved")
        stays(louder)
        click_selector(editor.web, button_selector("undo"))
        stays(source.name)
        other = media / "trigger-other.wav"
        generate_tone(other, 0.6)
        editor.note["Front"] = f"[sound:{other.name}]"
        editor._save_current_note()
        wait_for_condition(
            lambda: sound_filename(anki_mw.col.get_note(note.id)["Front"]) not in (other.name, source.name, louder),
            message="the rule did not work on a sound from elsewhere",
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_a_rule_writes_after_what_is_being_typed(anki_mw) -> None:
    """Anki's windows read the note anew after it, and what Anki had not saved yet was lost."""
    source = Path(anki_mw.col.media.dir()) / "trigger_typing.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    hooks = import_runtime_addon_module(".trigger_hooks")
    seen: list[str] = []
    try:
        wait_for_js_condition(editor.web, "document.querySelectorAll('.sae-controls').length", lambda count: count == 1)
        type_into_field(editor, "typed", 1)
        work = lambda: seen.append(anki_mw.col.get_note(note.id)["Back"])  # noqa: E731
        threading.Thread(target=lambda: hooks._alone(work), daemon=True).start()
        wait_for_condition(lambda: bool(seen), timeout=5.0)
        assert seen == ["typed"]
    finally:
        editor.set_note(None)
        parent.close()


def test_a_trigger_asks_for_the_collection_on_the_main_thread(anki_mw, monkeypatch) -> None:
    """Anki calls it a bug elsewhere. The wait for it ends with the profile: Anki waits for its threads at its end."""
    hooks = import_runtime_addon_module(".trigger_hooks")
    real, asked = anki_mw.taskman.run_in_background, []

    def run_in_background(*args: Any, **kwargs: Any) -> Any:
        asked.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(anki_mw.taskman, "run_in_background", run_in_background)
    answers: list[Any] = []
    worker = threading.Thread(target=lambda: answers.append(hooks._alone(lambda: "written")), daemon=True)
    worker.start()
    wait_for_condition(lambda: answers == ["written"], timeout=5.0)
    assert asked == [True]

    monkeypatch.setattr(hooks.runtime, "run_on_main", lambda _work: None)  # the main thread never gets to it
    monkeypatch.setattr(hooks, "_triggers", hooks.Triggers(anki_mw.col, Path("unused"), lambda _work: None))
    worker = threading.Thread(target=lambda: answers.append(hooks._alone(lambda: "late")), daemon=True)
    worker.start()
    worker.join(0.5)
    assert worker.is_alive()
    hooks.shutdown()
    worker.join(2.0)
    assert not worker.is_alive()
    assert answers == ["written", None]


@pytest.mark.allow_native_playback("stop")
def test_add_trigger_runs_graph_only_preset_and_replaces_target(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = real_clip(anki_mw, name="trigger_add_preset_graph_source.ogg")
    graph = preset("E2E Graph", graph=True)
    configure(
        anki_mw,
        audio_processing_presets=[graph],
        audio_trigger_rules=[
            rule(anki_mw, "e2e-add-graph", "add", action_type="preset", preset_id=graph["id"], target_field="Back")
        ],
    )
    note_id = add_note_in_add_window(anki_mw, source.name)

    def image() -> str:
        match = re.fullmatch(r'<img src="([^"]+\.svg)">', anki_mw.col.get_note(note_id)["Back"])
        return "" if match is None else match.group(1)

    wait_for_condition(lambda: bool(image()), timeout=30.0, message="the graph did not replace the target field")
    assert sound_filename(anki_mw.col.get_note(note_id)["Front"]) == source.name
    assert "<svg" in (media / image()).read_text(encoding="utf-8")


@pytest.mark.allow_native_playback("stop")
def test_add_trigger_converts_the_added_notes_audio_and_can_be_undone(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "trigger_add_convert_source.wav"
    generate_tone(source, 0.5)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "add")])
    note_id = add_note_in_add_window(anki_mw, source.name)
    converted(anki_mw, note_id, source.name)
    assert not state_entry(anki_mw, note_id, "e2e-edit-convert")
    anki_mw.col.undo()
    assert sound_filename(anki_mw.col.get_note(note_id)["Front"]) == source.name


@pytest.mark.allow_native_playback("stop")
def test_anki_does_not_wait_for_a_triggers_engine(anki_mw, monkeypatch) -> None:
    """While it works, the user goes on adding, saving and answering: all of that needs the collection."""
    source = "trigger_does_not_block.wav"
    generate_tone(Path(anki_mw.col.media.dir()) / source, 0.5)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "add")])
    hooks = import_runtime_addon_module(".trigger_hooks")
    working, go_on, real = threading.Event(), threading.Event(), hooks._call

    def slow(triggers: Any, job: Any) -> Any:
        call = real(triggers, job)

        def wait(method: str, params: dict[str, Any]) -> Any:
            working.set()
            go_on.wait(20)
            return call(method, params)

        return wait

    monkeypatch.setattr(hooks, "_call", slow)
    try:
        note_id = add_note_in_add_window(anki_mw, source)
        wait_for_condition(working.is_set, message="the trigger")
        counted = anki_mw.taskman.run_in_background(anki_mw.col.note_count)
        wait_for_condition(counted.done, timeout=5.0, message="the collection")
        assert source in anki_mw.col.get_note(note_id).fields[0]
    finally:
        go_on.set()
    wait_for_condition(lambda: ".mp3" in anki_mw.col.get_note(note_id).fields[0], message="the trigger's file")


@pytest.mark.allow_native_playback("stop")
def test_a_rule_for_edits_leaves_what_the_toolbar_made_in_the_add_window(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = media / "trigger-adding.wav"
    generate_tone(source, 0.5)
    faster = rule(anki_mw, "e2e-faster", "edit", operation="faster", parameters={"speed_step": 1.5})
    configure(anki_mw, audio_trigger_rules=[faster])
    made: list[str] = []

    def louder(editor: Any) -> None:
        wait_for_single_controls(editor, source.name)
        made.append(click_and_wait_for_new_file(editor, editor.note, media, "volume-up", source.name))

    note_id = add_note_in_add_window(anki_mw, source.name, louder)
    wait_for_condition(
        lambda: state_entry(anki_mw, note_id, "e2e-faster").get("last_handled_field_filename") == made[0],
        message="the rule does not know the sound",
    )
    assert sound_filename(anki_mw.col.get_note(note_id)["Front"]) == made[0]
    assert len(list(media.glob("trigger-adding_*"))) == 1, "the rule made a file"


CONVERT_MENU = '.sae-controls[data-sae-ord="0"] [data-sae-menu="convert"]'


def convert_by_hand(editor: Any, format_: str) -> None:
    click_selector(editor.web, CONVERT_MENU, timeout=5.0)
    click_selector(editor.web, f'[data-testid="sae-split-0-convert-preset-{format_}"]', timeout=5.0)
    click_selector(editor.web, button_selector("convert"), timeout=5.0)


def test_the_toolbar_writes_the_format_of_a_convert_rule_and_undo_goes_back(anki_mw) -> None:
    """An old WAV stayed one for good after Volume + (SPEC C55)."""
    media = Path(anki_mw.col.media.dir())
    source = media / "format-rule.wav"
    generate_tone(source, 0.6)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "edit")])
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)

    def shown() -> str:
        return sound_filename(anki_mw.col.get_note(note.id)["Front"])

    try:
        wait_for_single_controls(editor, source.name)
        louder = click_and_wait_for_new_file(editor, editor.note, media, "volume-up", source.name)
        assert louder.endswith(".mp3")
        QTest.qWait(1200)
        assert shown() == louder
        assert newest(media, source) == louder, "it was encoded twice"
        faster = click_and_wait_for_new_file(editor, editor.note, media, "faster", louder)
        assert faster.endswith(".mp3")
        for before in (louder, source.name):
            click_selector(editor.web, button_selector("undo"))
            wait_for_condition(lambda before=before: shown() == before, timeout=10.0, message="Undo did not go back")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_format_chosen_with_convert_stays_also_in_later_edits_and_after_a_restart(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = media / "format-hand.mp3"
    generate_tone(source, 0.6)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "edit")], output_format="mp3")
    note = basic_audio_note(anki_mw, source.name)
    hooks = import_runtime_addon_module(".trigger_hooks")

    def shown() -> str:
        return sound_filename(anki_mw.col.get_note(note.id)["Front"])

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        convert_by_hand(editor, "wav")
        wait_for_condition(lambda: shown().endswith(".wav"), timeout=20.0, message="Convert wrote no WAV")
        by_hand = shown()
        louder = click_and_wait_for_new_file(editor, editor.note, media, "volume-up", by_hand)
        assert louder.endswith(".wav")
        type_into_field(editor, "typed", 1, leave=True)
        QTest.qWait(1200)
        assert shown() == louder  # the rule leaves it, too
    finally:
        editor.set_note(None)
        parent.close()

    hooks.shutdown()  # what is only in memory goes with Anki
    assert hooks._chosen is None
    editor, parent = open_editor(anki_mw, anki_mw.col.get_note(note.id))
    try:
        wait_for_single_controls(editor, louder)
        faster = click_and_wait_for_new_file(editor, editor.note, media, "faster", louder)
        assert faster.endswith(".wav")
        convert_by_hand(editor, "mp3")
        wait_for_condition(lambda: shown().endswith(".mp3"), timeout=20.0, message="Convert wrote no MP3")
        assert click_and_wait_for_new_file(editor, editor.note, media, "volume-up", shown()).endswith(".mp3")
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.allow_native_playback("stop")
def test_a_rule_for_new_notes_gives_the_toolbar_its_format_in_the_add_window(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = media / "format-adding.wav"
    generate_tone(source, 0.6)
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "add")])
    made: list[str] = []

    def louder(editor: Any) -> None:
        wait_for_single_controls(editor, source.name)
        made.append(click_and_wait_for_new_file(editor, editor.note, media, "volume-up", source.name))

    note_id = add_note_in_add_window(anki_mw, source.name, louder)
    QTest.qWait(1200)
    assert made[0].endswith(".mp3")
    assert sound_filename(anki_mw.col.get_note(note_id)["Front"]) == made[0]


@pytest.mark.allow_native_playback("stop")
def test_a_format_chosen_in_the_add_window_stays_when_the_note_is_added(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = media / "format-adding-hand.mp3"
    generate_tone(source, 0.6)
    louder = rule(anki_mw, "e2e-louder", "add", operation="volume_up", parameters={"volume_step_db": 3})
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "add"), louder, convert(anki_mw, "edit")])
    made: list[str] = []

    def to_wav(editor: Any) -> None:
        wait_for_single_controls(editor, source.name)
        convert_by_hand(editor, "wav")
        wait_for_condition(
            lambda: sound_filename(editor.note["Front"]).endswith(".wav"), timeout=20.0, message="Convert wrote no WAV"
        )
        made.append(sound_filename(editor.note["Front"]))

    note_id = add_note_in_add_window(anki_mw, source.name, to_wav)

    def shown() -> str:
        return sound_filename(anki_mw.col.get_note(note_id)["Front"])

    wait_for_condition(lambda: shown() != made[0], timeout=20.0, message="the other rule did not run")
    by_rule = shown()
    assert by_rule.endswith(".wav")
    editor, parent = open_editor(anki_mw, anki_mw.col.get_note(note_id))
    try:
        wait_for_single_controls(editor, by_rule)
        type_into_field(editor, "typed", 1, leave=True)
        QTest.qWait(1200)
        assert shown() == by_rule
        assert click_and_wait_for_new_file(editor, editor.note, media, "faster", by_rule).endswith(".wav")
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize(
    "command",
    ["volume-up", "loudness", "denoise", "remove-pauses", "pitch-hum", "preset", "delete-selection", "delete-rest"],
)
def test_every_edit_of_the_toolbar_writes_the_rules_format(anki_mw, command: str) -> None:
    media = Path(anki_mw.col.media.dir())
    config_id = import_runtime_addon_module(".toolbar").config_id
    source = real_clip(anki_mw, SPEECH, f"format-{command}.ogg")
    flac = rule(anki_mw, "e2e-flac", "edit", operation="convert", parameters={"target_format": "flac"})
    configure(
        anki_mw,
        audio_trigger_rules=[flac],
        audio_processing_presets=[preset("Two", ("faster", {"speed_step": 1.25}), ("volume_up", {}))],
        visible_editor_buttons=[config_id(name) for name in ("graph", command, "undo")],
    )
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        if command.startswith("delete"):
            click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
            shift_drag(editor, 0.2, 0.5)
        made = click_and_wait_for_new_file(editor, editor.note, media, command, source.name)
        assert made.endswith(".flac")
        assert (media / made).read_bytes()[:4] == b"fLaC"
    finally:
        editor.set_note(None)
        parent.close()


def test_a_preset_that_converts_is_a_choice_of_format(anki_mw) -> None:
    media = Path(anki_mw.col.media.dir())
    source = media / "format-own-preset.mp3"
    generate_tone(source, 0.6)
    steps = ("convert", {"target_format": "wav"}), ("faster", {"speed_step": 1.25})
    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "edit")], audio_processing_presets=[preset("Own", *steps)])
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        made = click_and_wait_for_new_file(editor, editor.note, media, "preset", source.name)
        assert made.endswith(".wav")
        assert click_and_wait_for_new_file(editor, editor.note, media, "volume-up", made).endswith(".wav")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_copied_region_is_not_the_rules_sound(anki_mw) -> None:
    """Rules work on a field's first sound; the copy stands behind it."""
    source = real_clip(anki_mw, SPEECH, "format-copy.ogg")
    config_id = import_runtime_addon_module(".toolbar").config_id
    configure(
        anki_mw,
        audio_trigger_rules=[convert(anki_mw, "edit")],
        visible_editor_buttons=[config_id("graph"), "aqe:copy-selection"],
    )
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    note = editor.note
    try:
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        shift_drag(editor, 0.2, 0.5)
        click_selector(editor.web, button_selector("copy-selection"), timeout=5.0)
        wait_for_condition(lambda: note.fields[0].count("[sound:") == 2, timeout=20.0, message="no copy")
        assert note.fields[0].count(".ogg]") == 2
    finally:
        editor.set_note(None)
        parent.close()
