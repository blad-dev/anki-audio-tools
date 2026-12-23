"""Several audio files in one field: one toolbar with a file picker (SPEC C8, F-FLD-02, F-HIS).

v2 scenarios with no original (ACCEPTANCE.md marks them (v2)): the original edited only the first file.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from tests.e2e.conftest import ffmpeg_tool, import_runtime_addon_module
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    status_js,
    type_into_field,
    wait_for_single_controls,
)
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.persistent_undo_helpers import persistent_undo_db_path, reset_persistent_undo_db
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click, wait_for_playback
from tests.e2e.race_helpers import HeldReplies
from tests.media_oracles import probe_audio

# Every toolbar has the chip; a field with one file keeps it hidden (P1).
CHIP = '.sae-controls[data-sae-ord="0"] [data-sae-split="file"]:not([hidden]) > [data-sae-menu="file"]'
SOURCE_JS = "document.querySelector('.sae-controls[data-sae-ord=\"0\"]')?.dataset.saeSource ?? null"


def _tones(media_dir: Path, stem: str, durations: tuple[float, ...] = (2.0, 1.0)) -> list[Path]:
    files = [media_dir / f"{stem}_{index + 1}.wav" for index in range(len(durations))]
    for path, duration in zip(files, durations, strict=True):
        generate_tone(path, duration)
    return files


def _two_file_note(anki_mw, first: str, second: str, between: str = " text "):
    note = basic_audio_note(anki_mw, first)
    note["Front"] = f"[sound:{first}]{between}[sound:{second}]"
    anki_mw.col.update_note(note)
    return note


def _names(note) -> list[str]:
    refs = import_runtime_addon_module(".sound_refs").supported_sound_references(note.fields[0])
    return [ref.filename for ref in refs]


def _chip_is(editor, position: str, name: str) -> None:
    """The chip reads ``position`` and the (maybe shortened) name; its tooltip has the whole name.

    A chip that has the focus or the pointer has given its title to the tooltip, whose last line it is."""
    wait_for_js_condition(
        editor.web,
        "(n => n && [n.textContent, n.title || document.querySelector('.sae-tooltip')?.textContent.split('\\n').pop()])"
        f"(document.querySelector({json.dumps(CHIP)}))",
        lambda value: (
            value is not None and value[1] == name and value[0].startswith(f"{position} ") and value[0].endswith(" ▾")
        ),
        timeout=10.0,
    )


def _pick(editor, index: int) -> None:
    click_selector(editor.web, CHIP, timeout=5.0)
    item = f'.sae-controls[data-sae-ord="0"] [data-sae-file="{index}"]'
    wait_for_selector(editor.web, item, timeout=10.0)  # the first menu waits for editor-lazy.js (P12)
    click_selector(editor.web, item, timeout=5.0)


def _menu_labels(editor) -> list[list[object]]:
    click_selector(editor.web, CHIP, timeout=5.0)
    selector = json.dumps('.sae-controls[data-sae-ord="0"] [data-sae-file]')
    labels = wait_for_js_condition(
        editor.web,
        f"Array.from(document.querySelectorAll({selector}), (n) => [n.textContent, n.getAttribute('aria-checked')])",
        lambda value: bool(value),
        timeout=10.0,
    )
    click_selector(editor.web, CHIP, timeout=5.0)  # a second click closes it
    return labels


def _click_and_wait_for_file(editor, note, command: str, index: int) -> str:
    before = _names(note)[index]
    click_selector(editor.web, button_selector(command), timeout=5.0)
    wait_for_condition(
        lambda: _names(note)[index] != before and "__aqe_" in _names(note)[index],
        timeout=30.0,
        message=f"file {index + 1} was not replaced by a new file",
    )
    wait_for_js_condition(editor.web, status_js(), lambda text: text and not text.startswith("Processing"))
    return _names(note)[index]


def test_a_command_is_for_the_file_the_toolbar_shows(anki_mw) -> None:
    """The field can change without the page knowing yet: before Anki saves it, or while something runs."""
    media_dir = Path(anki_mw.col.media.dir())
    first, second, third = _tones(media_dir, "multi_moved", (1.0, 1.0, 1.0))
    note = _two_file_note(anki_mw, first.name, second.name, f"[sound:{third.name}]")
    editor, parent = open_editor(anki_mw, note)  # first, third, second
    try:
        wait_for_single_controls(editor, first.name)
        _pick(editor, 1)
        _chip_is(editor, "2/3", third.name)
        editor.note.fields[0] = f"[sound:{third.name}] [sound:{second.name}]"
        made = _click_and_wait_for_file(editor, note, "faster", 0)
        assert _names(note) == [made, second.name] and made.startswith(third.stem)

        _chip_is(editor, "1/2", made)
        editor.note.fields[0] = f"[sound:{second.name}]"  # which one the click means nobody knows
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        wait_for_js_condition(editor.web, status_js(), lambda text: "no longer in the field" in (text or ""))
        assert _names(note) == [second.name]
        wait_for_js_condition(editor.web, SOURCE_JS, lambda name: name == second.name)
    finally:
        editor.set_note(None)
        parent.close()


def _history_labels(editor, direction: str) -> list[str]:
    toggle = f'.sae-controls[data-sae-ord="0"] [data-sae-menu="{direction}"]'
    click_selector(editor.web, toggle, timeout=5.0)
    selector = json.dumps(f'.sae-controls[data-sae-ord="0"] [data-sae-history="{direction}"]')
    labels = wait_for_js_condition(
        editor.web,
        f"Array.from(document.querySelectorAll({selector})).map((node) => node.textContent)",
        lambda value: bool(value),
        timeout=10.0,
    )
    click_selector(editor.web, toggle, timeout=5.0)
    return labels


def _undo_enabled(editor) -> bool:
    return run_js_value(editor, f"!document.querySelector({json.dumps(button_selector('undo'))}).disabled")


def run_js_value(editor, expr: str):
    return wait_for_js_condition(editor.web, f"({expr})", lambda value: value is not None, timeout=5.0)


def _close(editor, parent) -> None:
    stop_audio(editor)
    editor.set_note(None)
    parent.close()


def test_one_file_field_has_no_file_picker(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    (source,) = _tones(media_dir, "editor_multi_one", (1.0,))
    note = basic_audio_note(anki_mw, source.name)
    note["Front"] = f"[sound:{source.name}] [sound:notes.txt]"
    anki_mw.col.update_note(note)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        assert run_js_value(editor, f"document.querySelectorAll({json.dumps(CHIP)}).length") == 0
    finally:
        _close(editor, parent)


def test_two_file_field_has_one_toolbar_whose_picker_starts_on_the_first_file(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_start")
    note = _two_file_note(anki_mw, first.name, second.name)
    long = media_dir / "editor_multi_a_very_long_sentence_recording_name_from_the_deck.wav"
    generate_tone(long, 1.0)
    other = _two_file_note(anki_mw, long.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _chip_is(editor, "1/2", first.name)
        assert run_js_value(editor, f"document.querySelector({json.dumps(CHIP)}).title") == first.name

        editor.set_note(other)
        wait_for_single_controls(editor, long.name)
        chip = run_js_value(editor, f"(n => [n.textContent, n.title])(document.querySelector({json.dumps(CHIP)}))")
        assert "…" in chip[0] and chip[0].startswith("1/2 editor_multi_") and chip[0].endswith("deck.wav ▾")
        assert len(chip[0]) < 40
        assert chip[1] == long.name
    finally:
        _close(editor, parent)


def test_picker_menu_switches_the_file_that_toolbar_graph_and_play_act_on(anki_mw, monkeypatch) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_switch")
    note = _two_file_note(anki_mw, first.name, second.name)
    configure(anki_mw, repeat_playback_by_default=False)
    revealed: list[Path] = []
    monkeypatch.setattr(import_runtime_addon_module(".file_reveal"), "reveal", revealed.append)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        assert _menu_labels(editor) == [[f"1 {first.name}", "true"], [f"2 {second.name}", "false"]]
        _pick(editor, 1)
        _chip_is(editor, "2/2", second.name)
        wait_for_js_condition(editor.web, SOURCE_JS, lambda value: value == second.name)

        trusted_click(editor, button_selector("play"))
        playing = wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert playing["src"] == second.name
        stop_audio(editor)

        click_selector(editor.web, button_selector("show-file"), timeout=5.0)
        wait_for_condition(lambda: revealed, timeout=5.0, message="Folder revealed nothing")
        assert revealed == [media_dir / second.name]
    finally:
        _close(editor, parent)


def test_edit_replaces_only_the_picked_file_reference(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_replace")
    note = _two_file_note(anki_mw, first.name, second.name, between=" <b>keep</b> ")
    first_bytes = first.read_bytes()
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _pick(editor, 1)
        generated = _click_and_wait_for_file(editor, note, "faster", 1)
        assert note.fields[0] == f"[sound:{first.name}] <b>keep</b> [sound:{generated}]"
        assert first.read_bytes() == first_bytes
        _chip_is(editor, "2/2", generated)
        wait_for_playback(editor, lambda state: state["src"] == generated)  # post-edit playback (F-PLY-03)
    finally:
        _close(editor, parent)


def test_each_file_keeps_its_own_edit_state_and_undo_redo(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_state", (2.0, 2.0))
    note = _two_file_note(anki_mw, first.name, second.name)
    ffprobe = ffmpeg_tool("ffprobe")
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _pick(editor, 1)
        _click_and_wait_for_file(editor, note, "faster", 1)
        twice = _click_and_wait_for_file(editor, note, "faster", 1)
        _pick(editor, 0)
        once = _click_and_wait_for_file(editor, note, "faster", 0)

        # Faster renders a file's own original with that file's own state (F-OPS-05).
        assert probe_audio(ffprobe, media_dir / once).duration_s == pytest.approx(2.0 / 1.5, abs=0.1)
        assert probe_audio(ffprobe, media_dir / twice).duration_s == pytest.approx(2.0 / 2.25, abs=0.1)
        assert _history_labels(editor, "undo") == ["Previous edit"]
        _pick(editor, 1)
        assert _history_labels(editor, "undo") == ["Increased speed to x1.5.", "Previous edit"]

        _pick(editor, 0)
        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: _names(note) == [first.name, twice], timeout=10.0, message="undo moved the wrong file"
        )
        _pick(editor, 1)
        wait_for_js_condition(
            editor.web, f"document.querySelector({json.dumps(button_selector('redo'))}).disabled", lambda v: v is True
        )
        assert _undo_enabled(editor)
    finally:
        _close(editor, parent)


def test_switching_file_stops_playback(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_stop", (3.0, 1.0))
    note = _two_file_note(anki_mw, first.name, second.name)
    configure(anki_mw, repeat_playback_by_default=True)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing" and state["src"] == first.name)
        _pick(editor, 1)
        stopped = wait_for_playback(editor, lambda state: state["state"] == "stopped")
        assert stopped["label"] == "Play"
        assert run_js_value(editor, "window.__snappyTest.playing(0)") is False

        trusted_click(editor, button_selector("play"))
        playing = wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert playing["src"] == second.name
        assert run_js_value(editor, "Math.round(window.__snappyTest.audio(0).currentTime * 1000)") < 900
    finally:
        _close(editor, parent)


def test_picker_is_locked_while_any_edit_runs(anki_mw, monkeypatch) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_lock")
    note = _two_file_note(anki_mw, first.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    held = HeldReplies(monkeypatch)
    try:
        wait_for_single_controls(editor, first.name)
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        held.wait_arrived()
        assert run_js_value(editor, f"document.querySelector({json.dumps(CHIP)}).disabled") is True
        run_js(editor.web, f"document.querySelector({json.dumps(CHIP)}).click()")
        assert run_js_value(editor, "document.querySelectorAll('[data-sae-file]').length") == 0
        held.allow_completion()
        wait_for_js_condition(
            editor.web, f"document.querySelector({json.dumps(CHIP)}).disabled", lambda value: value is False
        )
        _pick(editor, 1)
        _chip_is(editor, "2/2", second.name)
    finally:
        held.allow_completion()
        _close(editor, parent)


def test_hand_edit_keeps_histories_by_filename(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second, third = _tones(media_dir, "editor_multi_hand", (2.0, 1.0, 1.0))
    note = _two_file_note(anki_mw, first.name, second.name, between=" ")
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        edited = _click_and_wait_for_file(editor, note, "faster", 0)
        _pick(editor, 1)

        type_into_field(editor, f"[sound:{third.name}] [sound:{edited}] [sound:{second.name}]")
        _chip_is(editor, "3/3", second.name)
        _pick(editor, 1)
        assert _history_labels(editor, "undo") == ["Previous edit"]  # the first file's history moved with it
        _pick(editor, 0)
        assert run_js_value(editor, f"document.querySelector({json.dumps(button_selector('undo'))}).disabled") is True

        _pick(editor, 2)
        type_into_field(editor, f"[sound:{edited}]")
        wait_for_js_condition(editor.web, f"document.querySelectorAll({json.dumps(CHIP)}).length", lambda n: n == 0)
        wait_for_js_condition(editor.web, SOURCE_JS, lambda value: value == edited)
        assert _undo_enabled(editor)

        type_into_field(editor, f"[sound:{edited}] [sound:{second.name}]")
        _chip_is(editor, "1/2", edited)
    finally:
        _close(editor, parent)


def test_next_note_starts_on_the_first_file_again(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_next")
    (single,) = _tones(media_dir, "editor_multi_next_single", (1.0,))
    note = _two_file_note(anki_mw, first.name, second.name)
    other = basic_audio_note(anki_mw, single.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _pick(editor, 1)
        _chip_is(editor, "2/2", second.name)
        editor.set_note(other)
        wait_for_single_controls(editor, single.name)
        editor.set_note(note)
        wait_for_single_controls(editor, first.name)
        _chip_is(editor, "1/2", first.name)
    finally:
        _close(editor, parent)


def _wait_for_undo(editor, enabled: bool) -> None:
    wait_for_js_condition(
        editor.web,
        f"!document.querySelector({json.dumps(button_selector('undo'))}).disabled",
        lambda value: value is enabled,
        timeout=10.0,
    )


def test_persistent_undo_follows_each_file_chain_after_reopen(anki_mw) -> None:
    reset_persistent_undo_db(anki_mw)
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_persistent")
    note = _two_file_note(anki_mw, first.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _click_and_wait_for_file(editor, note, "faster", 0)
        _pick(editor, 1)
        _click_and_wait_for_file(editor, note, "slower", 1)
        _pick(editor, 0)
        last = _click_and_wait_for_file(editor, note, "volume-up", 0)
        edited = _names(note)
    finally:
        _close(editor, parent)

    reopened, reopened_parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(reopened, last)
        _wait_for_undo(reopened, True)
        # The persistent menu lists each row's own summary, newest first (F-HIS-02).
        assert _history_labels(reopened, "undo") == ["Increased volume by 15 dB.", "Increased speed to x1.5."]
        _pick(reopened, 1)
        assert _history_labels(reopened, "undo") == ["Decreased speed to x1.5."]
        click_selector(reopened.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: _names(note) == [edited[0], second.name],
            timeout=10.0,
            message=f"persistent undo of file 2 changed {_names(note)!r}",
        )
    finally:
        _close(reopened, reopened_parent)


def test_persistent_undo_rows_keep_the_original_schema(anki_mw) -> None:
    reset_persistent_undo_db(anki_mw)
    media_dir = Path(anki_mw.col.media.dir())
    first, second = _tones(media_dir, "editor_multi_rows")
    note = _two_file_note(anki_mw, first.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _pick(editor, 1)
        new_second = _click_and_wait_for_file(editor, note, "faster", 1)
        _pick(editor, 0)
        new_first = _click_and_wait_for_file(editor, note, "faster", 0)
    finally:
        _close(editor, parent)
    import_runtime_addon_module(".runtime").persistent_undo().wait()

    with closing(sqlite3.connect(persistent_undo_db_path(anki_mw))) as connection:
        columns = [row[1] for row in connection.execute("pragma table_info(persistent_undo_operations)")]
        rows = connection.execute(
            "select note_id, field_index, old_filename, new_filename from persistent_undo_operations order by id"
        ).fetchall()
    assert "file_index" not in columns and len(columns) == 19
    assert rows == [(note.id, 0, second.name, new_second), (note.id, 0, first.name, new_first)]


def test_editor_file_chip_sits_on_the_toolbar_border_and_moves_no_button(anki_mw) -> None:
    """Showing the chip must not relayout the toolbar (P1): it is out of the flow, on the top border."""
    first, second = _tones(Path(anki_mw.col.media.dir()), "chip_border")
    note = _two_file_note(anki_mw, first.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        _chip_is(editor, "1/2", first.name)
        measure = """(() => {
          const rect = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
          const bar = document.querySelector('.sae-controls[data-sae-ord="0"]');
          const split = bar.querySelector('[data-sae-split="file"]');
          const buttons = Array.from(bar.querySelectorAll('[data-sae-split]:not([data-sae-split="file"]) .sae-button'));
          const before = buttons.map(rect);
          split.hidden = true;
          const after = buttons.map(rect);
          split.hidden = false;
          const chip = rect(split);
          return {before, after, chip, bar: rect(bar), position: getComputedStyle(split).position};
        })()"""
        result = wait_for_js_condition(editor.web, measure, lambda value: value is not None, timeout=5.0)
        assert result["position"] == "absolute"
        assert result["before"] == result["after"]
        chip, bar = result["chip"], result["bar"]
        assert chip[1] < bar[1] < chip[3]  # the chip straddles the top border
    finally:
        editor.set_note(None)
        parent.close()


def test_switching_file_keeps_each_file_graph_cursor_and_selection(anki_mw) -> None:
    from tests.e2e.cursor_helpers import SPEECH, plain_drag, real_clip, shift_drag, wait_for_graph

    first = real_clip(anki_mw, SPEECH)
    second = real_clip(anki_mw, SPEECH.parent / "59ee74246d5fa0664820df3d6f5fc8bfb4bf79dd.m4a")
    note = _two_file_note(anki_mw, first.name, second.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        click_selector(editor.web, button_selector("graph"), timeout=5.0)
        a = wait_for_graph(editor, lambda s: s["sourceFilename"] == first.name and s["hasTrack"])
        d = a["durationMs"]
        shift_drag(editor, 0.25, 0.75)
        plain_drag(editor, 0.5, 0.5)
        wait_for_graph(
            editor, lambda s: abs(s["cursorMs"] - 0.5 * d) <= 2 and abs(s["selection"]["startMs"] - 0.25 * d) <= 2
        )

        _pick(editor, 1)  # the graph follows to the second file, whole clip selected, cursor at 0
        b = wait_for_graph(editor, lambda s: s["sourceFilename"] == second.name and s["hasTrack"])
        assert b["cursorMs"] == 0 and b["selection"]["startMs"] == 0 and b["selection"]["endMs"] == b["durationMs"]
        shift_drag(editor, 0.4, 0.6)
        wait_for_graph(editor, lambda s: abs(s["selection"]["startMs"] - 0.4 * b["durationMs"]) <= 2)

        _pick(editor, 0)  # the first file's cursor and selection are back
        back = wait_for_graph(editor, lambda s: s["sourceFilename"] == first.name and s["hasTrack"])
        assert abs(back["cursorMs"] - 0.5 * d) <= 2
        assert abs(back["selection"]["startMs"] - 0.25 * d) <= 2 and abs(back["selection"]["endMs"] - 0.75 * d) <= 2
    finally:
        _close(editor, parent)
