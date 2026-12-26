"""Same Loudness, Copy to field with its menus and "Remove again", slower playback, Space on the graph and the
keyboard shortcuts (SPEC C17 to C20), with real clicks and keys on a real recording."""

from __future__ import annotations

import json
import re
import subprocess  # nosec B404
from pathlib import Path

import pytest

from tests.e2e.browser_helpers import close_browser, open_browser, select_one
from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, is_range, open_real_graph_editor, real_clip, shift_drag
from tests.e2e.editor_helpers import (
    activate,
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    press_shortcut,
    sound_filename,
    status_js,
    type_into_field,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import (
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click, wait_for_playback
from tests.e2e.test_keyboard_only import press
from tests.media_oracles import probe_audio

BACK = '.sae-menu [data-sae-to="1"]'
METER = "loudnorm=dual_mono=true:print_format=json"
BUTTONS = ["aqe:play", "aqe:copy-file", "aqe:loudness", "aqe:undo", "aqe:redo"]
BUSY = "document.querySelector('.sae-controls').dataset.busy ?? ''"
SOURCES = "Array.from(document.querySelectorAll('.sae-controls')).map((node) => node.dataset.saeSource)"


def _shown(editor, *names: str) -> None:
    wait_for_js_condition(editor.web, SOURCES, lambda value: value == list(names))


def _field(note, ord_: int, expected: str) -> None:
    wait_for_condition(lambda: note.fields[ord_] == expected, message=f"field {ord_} is not {expected!r}")


def _meter(path: Path) -> tuple[float, float]:
    """(loudness, true peak) of ``path`` as ffmpeg measures them."""
    done = subprocess.run(  # nosec B603
        [str(ffmpeg_tool("ffmpeg")), "-nostdin", "-i", str(path), "-af", METER, "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    found = json.loads(re.findall(r"\{[^{}]*\}", done.stderr)[-1])
    return float(found["input_i"]), float(found["input_tp"])


@pytest.mark.parametrize("gain", ["-20dB", "6dB"], ids=["quiet", "loud"])
def test_same_loudness_brings_quiet_and_loud_clips_to_the_same_level(anki_mw, gain: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"editor_loudness{gain}.mp3"
    ffmpeg_convert(SPEECH, source, "-af", f"volume={gain}", "-b:a", "192k")
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, visible_editor_buttons=BUTTONS)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        name = click_and_wait_for_new_file(editor, note, media_dir, "loudness", source.name)
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Set to the same loudness.")
        loudness, peak = _meter(media_dir / name)
        assert loudness == pytest.approx(-16, abs=1)
        assert peak <= -1
        assert Path(name).suffix == ".mp3"
        trusted_click(editor, button_selector("undo"))
        wait_for_condition(lambda: sound_filename(note.fields[0]) == source.name, message="not undone")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_file_copied_into_another_field_plays_there_and_can_be_removed_again(anki_mw) -> None:
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    note.fields[1] = "<b>word</b>"
    anki_mw.col.update_note(note)
    front = note.fields[0]
    configure(anki_mw, repeat_playback_by_default=False, visible_editor_buttons=BUTTONS)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        for _ in range(2):  # the second time the field's toolbar is a new one again
            trusted_click(editor, button_selector("copy-file"))
            trusted_click(editor, BACK)
            _shown(editor, source.name, source.name)
            _field(note, 1, f"<b>word</b> [sound:{source.name}]")
            said = f"Copied {source.name} into Back."
            wait_for_js_condition(editor.web, status_js(), lambda text, said=said: text.startswith(said))
            trusted_click(editor, button_selector("play", 1))
            wait_for_playback(editor, lambda state: state["state"] == "playing", ord_=1)
            trusted_click(editor, ".sae-status button")
            _shown(editor, source.name)
            _field(note, 1, "<b>word</b>")
            wait_for_js_condition(editor.web, status_js(), lambda text: text == "Removed the copy again.")
        assert note.fields[0] == front
        assert source.is_file()
    finally:
        editor.set_note(None)
        parent.close()


def test_a_right_click_on_the_selection_copies_it_into_another_field(anki_mw) -> None:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    source = real_clip(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    note = editor.note
    front = note.fields[0]
    try:
        activate(editor)
        shift_drag(editor, 0.25, 0.75)
        state = wait_for_track(
            editor, lambda s: is_range(s["selection"], s["durationMs"] / 4, s["durationMs"] * 3 / 4, 10)
        )
        wanted = state["selection"]["endMs"] - state["selection"]["startMs"]
        plot = "document.querySelector('[data-testid=\"sae-graph-plot-0\"]').getBoundingClientRect()"
        box = wait_for_js(
            editor.web, f"(() => {{ const b = {plot}; return [b.left + b.width / 2, b.top + b.height / 2]; }})()"
        )
        at = QPoint(round(box[0]), round(box[1]))
        widget = editor.web.childAt(at) or editor.web
        QTest.mouseClick(
            widget, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, widget.mapFrom(editor.web, at)
        )
        items = "Array.from(document.querySelectorAll('.sae-menu [role^=menuitem]')).map((node) => node.textContent)"
        wait_for_js_condition(
            editor.web,
            items,
            lambda v: v == ["Play selection", "Copy Region", "Copy to field...", "Delete Region", "Delete the rest"],
        )
        trusted_click(editor, ".sae-menu [role^=menuitem]:nth-of-type(3)")
        trusted_click(editor, BACK)
        wait_for_condition(lambda: "__aqe_" in note.fields[1], timeout=30, message="nothing in Back")
        name = sound_filename(note.fields[1])
        assert probe_audio(ffmpeg_tool("ffprobe"), source.parent / name).duration_s * 1000 == pytest.approx(
            wanted, abs=60
        )
        _shown(editor, source.name, name)
        assert note.fields[0] == front
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("percent", [7, 50, 200])
def test_playback_at_another_speed_keeps_the_file_and_takes_that_much_longer(anki_mw, percent: int) -> None:
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, repeat_playback_by_default=False, playback_speed_percent=percent)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        rate = "(() => { const a = window.__snappyTest.audio(0); return [a.playbackRate, a.preservesPitch]; })()"
        wait_for_js_condition(editor.web, rate, lambda value: value == [percent / 100, True])
        clock = "(() => [performance.now(), window.__snappyTest.audio(0).currentTime * 1000])()"
        before = wait_for_js_condition(editor.web, clock, lambda value: value[1] > 10)
        after = wait_for_js_condition(editor.web, clock, lambda value: value[1] > before[1] + 5 * percent)
        assert (after[1] - before[1]) / (after[0] - before[0]) == pytest.approx(percent / 100, rel=0.2)
        assert sound_filename(note.fields[0]) == source.name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_a_shortcut_plays_from_the_beginning_while_it_plays(anki_mw) -> None:
    source = real_clip(anki_mw)
    configure(anki_mw, repeat_playback_by_default=False, playback_speed_percent=25)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        trusted_click(editor, button_selector("play"))
        at = "window.__snappyTest.audio(0)?.currentTime ?? 0"
        before = wait_for_js_condition(editor.web, at, lambda seconds: seconds > 0.25)
        activate(editor)
        press_shortcut(editor, "W")
        wait_for_js_condition(editor.web, at, lambda seconds: 0 < seconds < before)
        wait_for_playback(editor, lambda state: state["state"] == "playing")
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_the_fastest_playback_reaches_the_end(anki_mw) -> None:
    """Chromium plays up to 16 times as fast, and refuses anything beyond."""
    source = real_clip(anki_mw)
    configure(anki_mw, repeat_playback_by_default=False, playback_speed_percent=1600)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        trusted_click(editor, button_selector("play"))
        ended = "(() => { const a = window.__snappyTest.audio(0); return a && [a.playbackRate, a.ended]; })()"
        wait_for_js_condition(editor.web, ended, lambda value: value == [16, True])
        wait_for_playback(editor, lambda state: state["state"] == "stopped")
    finally:
        editor.set_note(None)
        parent.close()


def test_space_plays_and_pauses_after_a_click_on_the_graph(anki_mw) -> None:
    source = real_clip(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    front = editor.note.fields[0]
    try:
        activate(editor)
        trusted_pointer_to_selector(editor.web, '[data-testid="sae-graph-plot-0"]', click=True)
        press(editor, "Space")
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        press(editor, "Space")
        wait_for_playback(editor, lambda state: state["state"] == "paused")
        assert editor.note.fields[0] == front
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_the_shortcuts_work_while_typing_and_leave_the_text_alone(anki_mw) -> None:
    source = real_clip(anki_mw)
    note = basic_audio_note(anki_mw, source.name)
    media_dir = source.parent
    configure(anki_mw, repeat_playback_by_default=False, keyboard_shortcuts={"faster": "Ctrl+Shift+E"})
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        type_into_field(editor, "typed", 1)
        press_shortcut(editor, "Space")
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        press_shortcut(editor, "Space")
        wait_for_playback(editor, lambda state: state["state"] == "paused")
        press_shortcut(editor, "E")
        wait_for_condition(lambda: "__aqe_" in note.fields[0], timeout=30, message="not faster")
        faster = sound_filename(note.fields[0])
        assert (media_dir / faster).is_file()
        _shown(editor, faster)
        wait_for_js_condition(editor.web, BUSY, lambda value: value == "")
        press_shortcut(editor, "Z")
        wait_for_condition(lambda: sound_filename(note.fields[0]) == source.name, message="not undone")
        _shown(editor, source.name)
        wait_for_js_condition(editor.web, BUSY, lambda value: value == "")
        press_shortcut(editor, "Y")
        wait_for_condition(lambda: sound_filename(note.fields[0]) == faster, message="not redone")
        press_shortcut(editor, "G")
        wait_for_track(editor, lambda state: state["sourceFilename"] == faster)
        wait_for_condition(lambda: note.fields[1] == "typed", message=f"the text is {note.fields[1]!r}")
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_in_the_browser_a_key_is_the_toolbars_in_the_page_and_ankis_elsewhere(anki_mw) -> None:
    """SPEC C20: Anki's browser has Ctrl+Shift+S, G, L and Z in its menus, and Qt runs neither of two equal ones."""
    note = basic_audio_note(anki_mw, real_clip(anki_mw).name)
    browser = open_browser(anki_mw, (note,))
    editor = browser.editor
    ankis: list[str] = []
    actions = {name: getattr(browser.form, name) for name in ("actionReposition", "action_grade_now", "actionCardList")}
    try:
        select_one(browser, note.card_ids()[0])
        wait_for_condition(lambda: editor.note is not None, timeout=10.0, message="the editor shows no note")
        wait_for_js_condition(editor.web, "!!document.querySelector('.sae-controls')", bool, timeout=10.0)
        for name, action in actions.items():
            action.triggered.disconnect()  # its own window would open
            action.triggered.connect(lambda *_, name=name: ankis.append(name))
        run_js(editor.web, "window.saeKeys = []; window.__snappy.key = (command) => { window.saeKeys.push(command); }")
        type_into_field(editor, "typed", 1)
        ours = ["record-voice", "graph", "compare-recording", "undo"]
        for count, key in enumerate("SGLZ", start=1):  # the page's own Ctrl+Shift+Z is the text's Redo
            press_shortcut(editor, key)
            wait_for_js_condition(editor.web, "window.saeKeys.length", lambda found, count=count: found == count)
        wait_for_js_condition(editor.web, "window.saeKeys", lambda found: found == ours)
        assert ankis == []
        browser.form.tableView.setFocus()
        for key in "SGL":
            press_shortcut(editor, key)
        wait_for_condition(lambda: ankis == list(actions), timeout=5.0, message=f"Anki got {ankis}")
        wait_for_js_condition(editor.web, "window.saeKeys", lambda found: found == ours)
        assert note.id == editor.note.id and editor.note.fields[1] == "typed"
    finally:
        close_browser(browser)
