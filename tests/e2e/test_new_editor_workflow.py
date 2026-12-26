"""The toolbar in Anki's new editor (SPEC C39), which Anki opens with its experiment "Svelte editor" or with Shift."""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import aqt.editor
import aqt.utils
import pytest
from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from tests.e2e.browser_helpers import close_browser, open_browser, select_one
from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import (
    EditorTestParent,
    basic_audio_note,
    button_selector,
    sound_filename,
    type_into_field,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure, trusted_click
from tests.e2e.race_helpers import HeldReplies
from tests.e2e.test_editor_voice_recording_comparison_workflow import microphone  # noqa: F401

pytestmark = pytest.mark.skipif(not hasattr(aqt.editor, "NewEditor"), reason="this Anki has only the classic editor")
SOURCES = "Array.from(document.querySelectorAll('.sae-controls')).map((node) => node.dataset.saeSource)"
FIELDS = "(() => { try { return getNoteInfo().fields } catch { return null } })()"
# Every answer to "what is in this note?" comes 150 ms late.
SLOW_NOTE = """(() => { const { fetch } = window; window.fetch = async (...asked) => {
    const answer = await fetch(...asked);
    if (!String(asked[0].url ?? asked[0]).endsWith('/getNote')) return answer;
    const body = await answer.arrayBuffer();
    await new Promise((done) => setTimeout(done, 150));
    (asked[1]?.signal ?? asked[0].signal)?.throwIfAborted();
    return new Response(body, { status: answer.status, headers: answer.headers }); } })()"""


@pytest.fixture
def new_editor(anki_mw) -> Iterator[Any]:
    parent = EditorTestParent()
    container = QWidget(parent)
    parent.resize(1200, 800)
    parent.show()
    editor = aqt.editor.NewEditor(anki_mw, container, parent, editor_mode=aqt.editor.EditorMode.BROWSER)
    parent.editor = editor
    yield editor
    if not sip.isdeleted(parent):  # the test may have closed it
        parent.close()


@pytest.fixture
def add_window(anki_mw) -> Iterator[Any]:
    from aqt.addcards import NewAddCards

    window = NewAddCards(anki_mw)
    window.load_new_note(notetype_id=anki_mw.col.models.by_name("Basic")["id"])
    wait_for_js_condition(window.editor.web, FIELDS, lambda fields: fields == ["", ""], timeout=15.0)
    yield window
    window._close()


def tone(anki_mw, name: str) -> str:
    generate_tone(Path(anki_mw.col.media.dir()) / name, 0.5)
    return name


def stored(anki_mw, note: Any) -> list[str]:
    return list(anki_mw.col.get_note(note.id).fields)


def show(editor: Any, note: Any) -> None:
    """Anki 26's page sometimes drops the load of a note on a slow machine, and stays at the one before: once more.

    600 ms after it has loaded a note it stores the text of each field, in the note it shows by then: with a slow
    answer to the load of the next one that gets the text of the note before (Anki 26.11 and 26.12b1, without us too).
    So the page has asked for nothing more for a while first, and then it saves, as when Anki's browser goes on."""
    run_js(editor.web, "performance.clearResourceTimings(); window.__from = performance.now()")
    asked = "performance.getEntriesByType('resource').map((each) => each.responseEnd)"
    wait_for_js_condition(
        editor.web, f"performance.now() - Math.max(window.__from, ...{asked}) > 400", bool, timeout=20.0
    )
    page = "getNoteInfo().id"
    for _ in range(3):
        editor.call_after_note_saved(lambda: editor.set_note(note))
        with suppress(TimeoutError):
            wait_for_js_condition(editor.web, page, lambda shown: shown == str(note.id), timeout=3.0)
            return
    raise AssertionError("Anki does not show the note")


def edit(anki_mw, editor: Any, note: Any, command: str) -> str:
    """Click ``command``, and wait for the file that the collection then has."""
    before = stored(anki_mw, note)[0]
    click_selector(editor.web, button_selector(command), timeout=5.0)
    wait_for_condition(lambda: stored(anki_mw, note)[0] != before, timeout=20.0, message=f"{command} stored nothing")
    return sound_filename(stored(anki_mw, note)[0])


def a_moment(seconds: float = 0.4) -> None:
    """As long as nobody is faster: after a save Anki's page reads the note anew, over what is typed meanwhile."""
    until = time.monotonic() + seconds
    wait_for_condition(lambda: time.monotonic() > until, timeout=seconds + 2)


def all_is_written(editor: Any) -> None:
    """Our script has no edit left to store. On a slow machine that takes much longer than a_moment()."""
    wait = "(seen) => seen.then(() => (__snappyN.last === seen ? (window.idle = true) : wait(__snappyN.last)))"
    run_js(editor.web, f"window.idle = false; {{ const wait = {wait}; wait(__snappyN.last); }}")
    wait_for_js_condition(editor.web, "[window.idle]", lambda found: found == [True], timeout=30.0)


def put_in(editor: Any, ord_: int, html: str) -> None:
    """As by pasting: Anki stores it 0.6 s later."""
    fields = f"getNoteInfo().fields.map((old, at) => at === {ord_} ? {html!r} : old)"
    run_js(editor.web, f"setFields(['Front','Back'], {fields})")


def test_edits_are_stored_and_undone(anki_mw, new_editor) -> None:
    name = tone(anki_mw, "new_editor_one.wav")
    note = basic_audio_note(anki_mw, name)
    note["Back"] = '<img src="a b.png"> &amp; more'
    anki_mw.col.update_note(note)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)

    louder = edit(anki_mw, new_editor, note, "volume-up")
    assert louder != name
    wait_for_single_controls(new_editor, louder)
    twice = edit(anki_mw, new_editor, note, "volume-up")
    assert stored(anki_mw, note) == [f"Prompt [sound:{twice}]", '<img src="a b.png"> &amp; more']
    assert edit(anki_mw, new_editor, note, "undo") == louder
    assert edit(anki_mw, new_editor, note, "undo") == name
    assert edit(anki_mw, new_editor, note, "redo") == louder


def test_undo_goes_on_when_the_page_reads_the_note_slowly(anki_mw, new_editor) -> None:
    """For a moment it then has the text from before our change: that is not the user's, and ends no history."""
    name = tone(anki_mw, "new_editor_slow.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    run_js(new_editor.web, SLOW_NOTE)
    louder = edit(anki_mw, new_editor, note, "volume-up")
    twice = edit(anki_mw, new_editor, note, "volume-up")
    made = [edit(anki_mw, new_editor, note, command) for command in ("undo", "undo", "redo", "redo")]
    assert made == [louder, name, louder, twice]


# Anki's page reads the note anew after each save, and slow machines are still at it during the next one. That older
# reading has the text from before our change. These two bring it about: ``__older`` begins it in the middle of a save.
OLDER_READING = """(() => {
    const { fetch } = window, { onOperationDidExecute } = anki;
    const wait = (ms) => new Promise((done) => setTimeout(done, ms));
    const read = () => onOperationDidExecute({ noteText: true });
    anki.onOperationDidExecute = (...told) => void setTimeout(onOperationDidExecute, 1200, ...told);
    let older = false, hold = 0, landed;
    window.fetch = async (...asked) => {
        const url = String(asked[0].url ?? asked[0]);
        const alive = () => (asked[1]?.signal ?? asked[0].signal)?.throwIfAborted();
        if (url.endsWith('/decodeIriPaths') && window.__older) { // the page is about to store a field
            window.__older = false;
            older = true;
            const there = new Promise((done) => (landed = done));
            read();
            await there;
        }
        if (CUT_OFF && url.endsWith('/encodeIriPaths') && older) { // it has the older note, but does not show it yet
            older = false;
            hold = 600;
            read();
            landed();
            alive();
        }
        const answer = await fetch(...asked);
        if (!url.endsWith('/getNote') || !(older || hold)) return answer;
        const body = await answer.arrayBuffer();
        if (!CUT_OFF) {
            older = false;
            landed();
            await wait(400);
        }
        const ms = hold;
        hold = 0;
        await wait(ms);
        alive();
        return new Response(body, { status: answer.status, headers: answer.headers });
    } })()"""


@pytest.mark.parametrize("cut_off", [True, False], ids=["cut-off-while-it-stores", "long-after-it-stored"])
def test_no_edit_is_lost_when_the_page_has_an_older_reading_of_the_note(anki_mw, new_editor, cut_off: bool) -> None:
    """In the middle of the save the change was never stored. Later it looked like the user's, and ended the history."""
    name = tone(anki_mw, f"new_editor_older_{cut_off}.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    run_js(new_editor.web, OLDER_READING.replace("CUT_OFF", str(cut_off).lower()))

    def edited(command: str) -> str:
        run_js(new_editor.web, "window.__older = true")
        made = edit(anki_mw, new_editor, note, command)
        a_moment(0.8)
        assert sound_filename(stored(anki_mw, note)[0]) == made
        return made

    louder, twice = edited("volume-up"), edited("volume-up")
    assert [edited(command) for command in ("undo", "undo", "redo", "redo")] == [louder, name, louder, twice]


def test_what_was_just_typed_stays(anki_mw, new_editor) -> None:
    name = tone(anki_mw, "new_editor_typing.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    put_in(new_editor, 1, "typed")
    typing = "document.querySelector('.field-container').dispatchEvent(new Event('input', { bubbles: true }))"
    run_js(new_editor.web, typing)
    edit(anki_mw, new_editor, note, "volume-up")
    assert stored(anki_mw, note)[1] == "typed"


def test_what_is_typed_while_an_edit_is_on_its_way_stays(anki_mw, new_editor) -> None:
    """Between our question what the fields have and our change to one of them."""
    name = tone(anki_mw, "new_editor_meanwhile.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    script = """(() => { const write = __snappyN.write.bind(__snappyN);
        __snappyN.write = (...change) => {
            __snappyN.write = write;
            setFields(['Front', 'Back'], getNoteInfo().fields.map((old, at) => at === 1 ? 'typed' : old));
            document.querySelector('.field-container').dispatchEvent(new Event('input', { bubbles: true }));
            write(...change);
        } })()"""
    run_js(new_editor.web, script)
    louder = edit(anki_mw, new_editor, note, "volume-up")
    a_moment()
    assert stored(anki_mw, note) == [f"Prompt [sound:{louder}]", "typed"]
    assert edit(anki_mw, new_editor, note, "undo") == name
    assert stored(anki_mw, note)[1] == "typed"


@pytest.mark.parametrize("slow", [False, True])
@pytest.mark.parametrize("pause", [0, 450])
@pytest.mark.parametrize("ord_", [0, 1])
def test_what_is_typed_on_and_on_beside_an_edit_stays(anki_mw, new_editor, ord_: int, pause: int, slow: bool) -> None:
    """Anki's page reads the note anew after each save, over what was typed since, and an edit's text was made before
    it: letters in the middle were gone, in the sound's own field all of them."""
    name = tone(anki_mw, "new_editor_typist.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    if slow:
        run_js(new_editor.web, SLOW_NOTE)
    sound = f"[sound:{name}] " if ord_ == 0 else ""
    type_into_field(new_editor, f"{sound}a", ord_)  # over what was there
    run_js(new_editor.web, "document.querySelector('[data-sae-command=slower]').click()")
    QTest.qWait(pause)  # the hand goes back to the keys
    text = "abcdefghijklmnopqrstuvwxyz0123456789"
    for letter in text[1:]:
        QTest.keyClicks(QApplication.focusWidget(), letter)
        QTest.qWait(50)
        if letter in "cfimpsv":
            QTest.keyClicks(QApplication.focusWidget(), "!")
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Backspace)
            QTest.qWait(50)
    wait_for_condition(lambda: "__aqe_" in stored(anki_mw, note)[0], timeout=15.0, message="the edit is not stored")

    def all_there() -> bool:
        before, _, typed = stored(anki_mw, note)[ord_].rpartition("] ")
        return typed == text and ("__aqe_" in before) == (ord_ == 0)

    wait_for_condition(all_there, timeout=5.0, message="letters are gone")


def test_the_next_note_gets_its_own_toolbar(anki_mw, new_editor) -> None:
    first, second = (basic_audio_note(anki_mw, tone(anki_mw, f"new_editor_{name}.wav")) for name in ("a", "b"))
    silent = basic_audio_note(anki_mw)
    configure(anki_mw)
    new_editor.set_note(first)
    wait_for_single_controls(new_editor, "new_editor_a.wav", timeout=15.0)
    show(new_editor, second)
    wait_for_single_controls(new_editor, "new_editor_b.wav")
    edit(anki_mw, new_editor, second, "volume-up")
    assert sound_filename(stored(anki_mw, first)[0]) == "new_editor_a.wav"
    show(new_editor, silent)
    wait_for_js_condition(new_editor.web, SOURCES, lambda names: names == [], timeout=5.0)


def test_a_note_told_with_a_field_of_the_one_before_gets_its_toolbar_once_that_is_corrected(
    anki_mw, new_editor
) -> None:
    """From three fields to two, Anki's page has the third one for a moment more. The note stayed without a toolbar."""
    note = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_left_over.wav"))
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, "new_editor_left_over.wav", timeout=15.0)
    ours = import_runtime_addon_module(".new_editor").of(new_editor)
    said = {"load": ours._load + 1, "writes": ours._writes, "id": str(note.id), "mid": str(note.mid)}
    ours.told({**said, "fields": [*note.fields, "left over"]})
    assert ours.note is None
    ours.told({**said, "fields": list(note.fields)})
    assert ours.note is not None and ours.note.id == note.id
    wait_for_single_controls(new_editor, "new_editor_left_over.wav", timeout=15.0)


def test_a_note_told_with_the_text_of_the_one_before_has_no_toolbar_left_over(anki_mw, new_editor) -> None:
    """Anki's page names the next note a moment before it has its fields. A silent note kept an empty toolbar."""
    before = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_before.wav"))
    silent = basic_audio_note(anki_mw)
    configure(anki_mw)
    new_editor.set_note(before)
    wait_for_single_controls(new_editor, "new_editor_before.wav", timeout=15.0)
    show(new_editor, silent)
    wait_for_js_condition(new_editor.web, SOURCES, lambda names: names == [], timeout=5.0)
    ours = import_runtime_addon_module(".new_editor").of(new_editor)
    said = {"load": ours._load + 1, "writes": ours._writes, "id": str(silent.id), "mid": str(silent.mid)}
    ours.told({**said, "fields": list(before.fields)})
    wait_for_single_controls(new_editor, "new_editor_before.wav")
    ours.told({**said, "fields": list(silent.fields)})
    wait_for_js_condition(new_editor.web, SOURCES, lambda names: names == [], timeout=5.0)
    # Or a moment after it has them, for as long as Anki's page needs to correct itself.
    said["load"] += 1
    for typed in (False, True):
        ours.told({**said, "fields": list(silent.fields)})
        wait_for_js_condition(new_editor.web, SOURCES, lambda names: names == [], timeout=5.0)
        ours.told({**said, "fields": list(before.fields), "typed": typed})
        wait_for_single_controls(new_editor, "new_editor_before.wav")
        ours.told({**said, "fields": list(silent.fields), "typed": typed})
        left = [None] if typed else []  # what the user takes out keeps its toolbar, with Undo
        wait_for_js_condition(new_editor.web, SOURCES, lambda names, left=left: names == left, timeout=5.0)


def test_a_sound_that_was_gone_for_a_moment_has_its_toolbar_again(anki_mw, new_editor) -> None:
    """Anki's page can have the text of the note before, without a sound, and correct it. The toolbar stayed empty."""
    note = basic_audio_note(anki_mw, name := tone(anki_mw, "new_editor_gone.wav"))
    configure(anki_mw)
    show(new_editor, note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    ours = import_runtime_addon_module(".new_editor").of(new_editor)
    said = {"load": ours._load, "writes": ours._writes, "id": str(note.id), "mid": str(note.mid)}
    ours.told({**said, "fields": ["Prompt", *note.fields[1:]]})
    wait_for_js_condition(new_editor.web, SOURCES, lambda names: names == [None], timeout=5.0)
    ours.told({**said, "fields": list(note.fields)})
    wait_for_single_controls(new_editor, name, timeout=5.0)
    edit(anki_mw, new_editor, note, "volume-up")


def test_a_field_of_the_note_before_that_comes_late_ends_the_toolbar_until_it_is_gone(anki_mw, new_editor) -> None:
    """Anki's page can give the note a field too many also after it was shown. Anki cannot store it then, nor can we."""
    note = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_late_field.wav"))
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, "new_editor_late_field.wav", timeout=15.0)
    ours = import_runtime_addon_module(".new_editor").of(new_editor)
    said = {"load": ours._load, "writes": ours._writes, "id": str(note.id), "mid": str(note.mid)}
    ours.told({**said, "fields": [*note.fields, "left over"]})
    assert ours.note is None
    ours.told({**said, "fields": list(note.fields)})
    assert ours.note is not None and ours.note.fields == note.fields
    wait_for_single_controls(new_editor, "new_editor_late_field.wav", timeout=15.0)


def test_nothing_is_analyzed_for_a_window_that_has_closed(anki_mw, new_editor, monkeypatch) -> None:
    note = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_closed.wav"))
    asked: list[str] = []
    monkeypatch.setattr(
        import_runtime_addon_module(".graph_prefetch").GraphPrefetch, "fire", lambda _self: asked.append("fire")
    )
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, "new_editor_closed.wav", timeout=15.0)
    asked.clear()
    session = import_runtime_addon_module(".editor_session")
    ours = import_runtime_addon_module(".new_editor").of(new_editor)
    session.prefetch(
        ours, session.current_config(), [fs for files in session.SESSIONS[ours].fields.values() for fs in files]
    )
    new_editor.parentWindow.close()
    a_moment(1.0)
    assert asked == []


def test_anki_undo_takes_the_edit_back_in_the_toolbar_too(anki_mw, new_editor) -> None:
    name = tone(anki_mw, "new_editor_anki_undo.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    wait_for_single_controls(new_editor, edit(anki_mw, new_editor, note, "volume-up"))
    a_moment()
    anki_mw.undo()
    wait_for_condition(lambda: name in stored(anki_mw, note)[0], timeout=5.0, message="Anki undid nothing")
    wait_for_single_controls(new_editor, name)
    aqt.utils._tooltipLabel.hide()  # Anki says what it undid


def test_in_the_browser(anki_mw) -> None:
    name = tone(anki_mw, "new_editor_browser.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    browser = open_browser(anki_mw, (note,), new_editor=True)
    try:
        assert isinstance(browser.editor, aqt.editor.NewEditor)
        wait_for_single_controls(browser.editor, name, timeout=15.0)
        louder = edit(anki_mw, browser.editor, note, "volume-up")
        wait_for_single_controls(browser.editor, louder)
    finally:
        close_browser(browser)


@pytest.mark.parametrize("kind", ["classic", "new"])
def test_nothing_plays_or_records_once_the_browser_has_hidden_the_editor(anki_mw, microphone, kind: str) -> None:  # noqa: F811
    """With several cards selected it shows none of them: neither Pause nor Stop is there."""
    name = tone(anki_mw, f"new_editor_hidden_{kind}.wav")
    notes = (basic_audio_note(anki_mw, name), basic_audio_note(anki_mw))
    configure(
        anki_mw,
        repeat_playback_by_default=True,
        visible_editor_buttons=["aqe:play", "aqe:analyze", "aqe:record-voice"],
    )
    browser = open_browser(anki_mw, notes, new_editor=kind == "new")
    try:
        web, playing = browser.editor.web, "window.__snappyTest?.playback(0)?.state"
        select_one(browser, notes[0].card_ids()[0])
        wait_for_single_controls(browser.editor, name, timeout=15.0)
        trusted_click(browser.editor, button_selector("play"))
        wait_for_js_condition(web, playing, lambda state: state == "playing", timeout=5.0)
        browser.table.select_all()
        wait_for_js_condition(web, playing, lambda state: state != "playing")
        select_one(browser, notes[0].card_ids()[0])
        a_moment(1.0)  # the toolbar from before is still there until the page has the note again
        wait_for_single_controls(browser.editor, name, timeout=15.0)
        click_graph_and_wait(browser.editor)
        click_selector(web, button_selector("record-voice"), timeout=5.0)
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=15.0)
        browser.table.select_all()
        wait_for_condition(lambda: microphone.calls == ["start", "cancel"], timeout=5.0)
    finally:
        close_browser(browser)


def test_audio_pasted_during_an_edit_gets_its_toolbar_once_that_is_over(anki_mw, new_editor, monkeypatch) -> None:
    names = [tone(anki_mw, f"new_editor_meanwhile_{side}.wav") for side in ("front", "back")]
    note = basic_audio_note(anki_mw, names[0])
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, names[0], timeout=15.0)
    held = HeldReplies(monkeypatch)
    click_selector(new_editor.web, button_selector("volume-up"), timeout=5.0)
    held.wait_arrived()
    put_in(new_editor, 1, f"[sound:{names[1]}]")
    a_moment(1.0)
    held.allow_completion()
    wait_for_js_condition(new_editor.web, SOURCES, lambda found: found[1:] == names[1:], timeout=5.0)


def test_an_answer_for_a_window_that_has_closed_is_dropped(anki_mw, new_editor) -> None:
    note = import_runtime_addon_module(".new_editor").NewEditorNote(new_editor)
    done: list[bool] = []
    new_editor.parentWindow.close()
    assert note.web is None
    note.when_current(lambda: done.append(True), typed=False)
    assert done == []
    # Nor does a last word of its page about a note matter any more.
    shown = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_closed.wav"))
    note.told({"load": 1, "writes": 0, "id": str(shown.id), "mid": str(shown.mid), "fields": list(shown.fields)})
    assert note.note is None


def test_a_field_gets_its_toolbar_when_audio_comes_and_loses_it_when_it_goes(anki_mw, new_editor) -> None:
    names = [tone(anki_mw, f"new_editor_field_{side}.wav") for side in ("front", "back")]
    note = basic_audio_note(anki_mw, names[0])
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, names[0], timeout=15.0)
    put_in(new_editor, 1, f"[sound:{names[1]}]")
    wait_for_js_condition(new_editor.web, SOURCES, lambda found: found == names, timeout=5.0)
    click_selector(new_editor.web, button_selector("volume-up", 1), timeout=5.0)
    wait_for_condition(
        lambda: names[1] not in stored(anki_mw, note)[1], timeout=20.0, message="the new toolbar changed nothing"
    )
    all_is_written(new_editor)  # what a script changes meanwhile is not held back, as a user's keys are
    a_moment()
    put_in(new_editor, 0, "")
    wait_for_js_condition(new_editor.web, SOURCES, lambda found: names[0] not in found, timeout=5.0)


def test_a_note_that_anki_stops_loading_is_no_error(anki_mw, new_editor) -> None:
    """When the next one comes. It is Anki's error, but goes through our script; the fixtures look into the log."""
    configure(anki_mw)
    name = tone(anki_mw, "new_editor_stopped.wav")
    new_editor.set_note(basic_audio_note(anki_mw, name))
    wait_for_single_controls(new_editor, name, timeout=15.0)
    reason = "Object.assign(new DOMException('stopped', 'AbortError'), {stack: 'at http://x/web/editor-svelte.js:1:1'})"
    event = f"new PromiseRejectionEvent('unhandledrejection', {{promise: Promise.resolve(), reason: {reason}}})"
    run_js(new_editor.web, f"window.dispatchEvent({event})")
    a_moment()


@pytest.fixture
def another_window(anki_mw, monkeypatch) -> None:
    """The user has gone on to another window: Anki takes the active one for the origin of what a page stores."""
    from aqt import mediasrv

    monkeypatch.setattr(mediasrv, "active_window_or_main", lambda: anki_mw)


@pytest.mark.usefixtures("another_window")
def test_a_note_in_the_add_window(anki_mw, add_window, monkeypatch) -> None:
    """There Python has no note at all: neither its id nor a hook when it is added."""
    trigger_hooks = import_runtime_addon_module(".trigger_hooks")
    ran: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(trigger_hooks, "_run", lambda event, note: ran.append((event, list(note.fields))))
    name = tone(anki_mw, "new_editor_add.wav")
    configure(anki_mw)
    editor = add_window.editor
    put_in(editor, 0, f"word [sound:{name}]")
    wait_for_single_controls(editor, name, timeout=10.0)
    click_selector(editor.web, button_selector("volume-up"), timeout=5.0)
    louder = wait_for_js_condition(
        editor.web, SOURCES, lambda names: len(names) == 1 and names != [name], timeout=20.0
    )[0]
    basic_audio_note(anki_mw, name)  # by another add-on
    anki_mw.reset()
    before = anki_mw.col.note_count()
    a_moment()
    assert ran == []
    run_js(editor.web, "[...document.querySelectorAll('button.primary')].find((b) => b.innerText === 'Add').click()")
    wait_for_condition(lambda: anki_mw.col.note_count() == before + 1, timeout=10.0, message="Anki added no note")
    added = anki_mw.col.get_note(anki_mw.col.db.scalar("select max(id) from notes"))
    assert added.fields[0] == f"word [sound:{louder}]"
    wait_for_js_condition(editor.web, SOURCES, lambda names: names == [], timeout=5.0)
    wait_for_condition(lambda: bool(ran), timeout=5.0, message="no trigger ran")
    a_moment()
    assert ran == [("add", added.fields)]


@pytest.mark.usefixtures("another_window")
def test_triggers_run_once_the_page_has_saved(anki_mw, new_editor, monkeypatch) -> None:
    trigger_hooks = import_runtime_addon_module(".trigger_hooks")
    ran: list[tuple[str, str]] = []
    monkeypatch.setattr(trigger_hooks, "_run", lambda event, note: ran.append((event, note["Back"])))
    note = basic_audio_note(anki_mw, tone(anki_mw, "new_editor_trigger.wav"))
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, "new_editor_trigger.wav", timeout=15.0)
    assert ran == []
    put_in(new_editor, 1, "changed")
    wait_for_condition(lambda: bool(ran), timeout=5.0, message="no trigger ran")
    assert ran == [("edit", "changed")]


def an_exchange(anki_mw, editor, name: str, text: str = "word", *, html: bool = False, ms: int = 150):
    """``text`` in the back field, and an edit that is just being stored, on a slow page: the note, where keys go."""
    note = basic_audio_note(anki_mw, tone(anki_mw, name))
    configure(anki_mw)
    editor.set_note(note)
    wait_for_single_controls(editor, name, timeout=15.0)
    type_into_field(editor, text, 1)
    if html:
        open_html_view(editor, text)
    begin_exchange(editor, ms)
    return note, QApplication.focusWidget()


def open_html_view(editor, text: str) -> None:
    """Of the back field, which has ``text``, with the caret at its end."""
    field = "document.querySelector('.field-container[data-index=\"1\"]')"
    run_js(editor.web, f"{field}.querySelector('.plain-text-badge').click()")
    cm = f"{field}.querySelector('.CodeMirror')?.CodeMirror"
    wait_for_js_condition(editor.web, f"{cm}?.getValue()", lambda value: value == text)
    run_js(editor.web, f"{cm}.focus(); {cm}.setCursor(9, 9)")
    a_moment()


def begin_exchange(editor, ms: int = 150) -> None:
    run_js(editor.web, SLOW_NOTE.replace("150", str(ms)))
    count = "{ const save = window.saveNow; window.saveNow = (...a) => (saving++, save(...a)); }"
    run_js(editor.web, f"window.saving = 0; {count}")
    run_js(editor.web, "document.querySelector('[data-sae-command=slower]').click()")
    wait_for_js_condition(editor.web, "window.saving", bool, timeout=5.0)


@pytest.mark.parametrize("how", ["next note", "close"])
@pytest.mark.parametrize("late", [0, 200, 380])
def test_keys_pressed_while_an_edit_is_stored_stay_when_the_user_goes_on(anki_mw, late: int, how: str) -> None:
    """Anki saves what the page has before it goes on: without what we held back, the letters were gone."""
    name, other = tone(anki_mw, "new_editor_leaves.wav"), tone(anki_mw, "new_editor_left_for.wav")
    note, following = basic_audio_note(anki_mw, name), basic_audio_note(anki_mw, other)
    configure(anki_mw)
    browser = open_browser(anki_mw, (note, following), new_editor=True)
    try:
        select_one(browser, note.card_ids()[0])
        wait_for_single_controls(browser.editor, name, timeout=15.0)
        type_into_field(browser.editor, "word", 1)
        begin_exchange(browser.editor)
        QTest.qWait(late)
        QTest.keyClicks(QApplication.focusWidget(), "abc")
        if how == "next note":
            select_one(browser, following.card_ids()[0])
            wait_for_single_controls(browser.editor, other, timeout=15.0)
    finally:
        close_browser(browser)
    wait_for_condition(lambda: stored(anki_mw, note)[1] == "wordabc", timeout=5.0, message="letters are gone")
    assert stored(anki_mw, following)[1] == "Back"


def test_keys_pressed_in_the_html_view_while_an_edit_is_stored_keep_their_order(anki_mw, new_editor) -> None:
    note, page = an_exchange(anki_mw, new_editor, "new_editor_html.wav", html=True)
    QTest.keyClicks(page, "abc")
    QTest.keyClick(page, Qt.Key.Key_Backspace)
    QTest.keyClicks(page, "d")
    QTest.keyClick(page, Qt.Key.Key_Home)
    QTest.keyClicks(page, "Y")
    wait_for_condition(lambda: "__aqe_" in stored(anki_mw, note)[0], timeout=15.0, message="the edit is not stored")
    wait_for_condition(lambda: stored(anki_mw, note)[1] == "Ywordabd", timeout=5.0, message="another order")


@pytest.mark.parametrize("slow", [False, True])
@pytest.mark.parametrize("where", ["the sound's field", "another field", "a second line", "the HTML view"])
def test_the_caret_stays_where_it_was_when_an_edit_is_stored(anki_mw, new_editor, where: str, slow: bool) -> None:
    """Anki's page puts it at the end of a field it reads anew; what is typed on in the middle then went there."""
    name = tone(anki_mw, "new_editor_caret.wav")
    note = basic_audio_note(anki_mw, name)
    configure(anki_mw)
    new_editor.set_note(note)
    wait_for_single_controls(new_editor, name, timeout=15.0)
    if slow:
        run_js(new_editor.web, SLOW_NOTE)
    ord_ = 0 if where == "the sound's field" else 1
    type_into_field(new_editor, f"[sound:{name}]" if ord_ == 0 else "a", ord_)
    if where == "a second line":
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
    QTest.keyClicks(QApplication.focusWidget(), "word")
    if where == "the HTML view":
        open_html_view(new_editor, "aword")
    page = QApplication.focusWidget()
    QTest.keyClick(page, Qt.Key.Key_Left)
    QTest.keyClick(page, Qt.Key.Key_Left)
    QTest.keyClicks(page, "1")
    run_js(new_editor.web, "document.querySelector('[data-sae-command=slower]').click()")
    for letter in "23456789":
        QTest.qWait(460 if letter == "5" else 120)
        QTest.keyClicks(page, letter)
    wait_for_condition(lambda: "__aqe_" in stored(anki_mw, note)[0], timeout=15.0, message="the edit is not stored")
    typed = "wo123456789rd"
    wait_for_condition(lambda: typed in stored(anki_mw, note)[ord_], timeout=5.0, message="not in the middle")


def test_keys_pressed_while_an_edit_is_stored_keep_their_order(anki_mw, new_editor) -> None:
    note, page = an_exchange(anki_mw, new_editor, "new_editor_order.wav")
    QTest.keyClicks(page, "abc")
    QTest.keyClick(page, Qt.Key.Key_Left)
    QTest.keyClicks(page, "X")
    QTest.keyClick(page, Qt.Key.Key_Home)
    QTest.keyClicks(page, "Y")
    wait_for_condition(lambda: "__aqe_" in stored(anki_mw, note)[0], timeout=15.0, message="the edit is not stored")
    wait_for_condition(lambda: stored(anki_mw, note)[1] == "YwordabXc", timeout=5.0, message="another order")


def test_a_click_into_another_field_while_an_edit_is_stored(anki_mw, new_editor) -> None:
    note, page = an_exchange(anki_mw, new_editor, "new_editor_click.wav", ms=700)
    QTest.keyClicks(page, "abc")
    trusted_pointer_to_selector(new_editor.web, '.field-container[data-index="0"] .rich-text-input', click=True)
    assert wait_for_js_condition(new_editor.web, "[Array.isArray(__snappyN.held)]") == [True], "the click came too late"
    QTest.keyClick(page, Qt.Key.Key_Home)
    QTest.keyClicks(page, "Z")
    wait_for_condition(lambda: "__aqe_" in stored(anki_mw, note)[0], timeout=15.0, message="the edit is not stored")
    wait_for_condition(lambda: stored(anki_mw, note)[1] == "wordabc", timeout=5.0, message="not in its field")
    wait_for_condition(
        lambda: stored(anki_mw, note)[0].startswith("ZPrompt "), timeout=5.0, message="not where clicked"
    )
    assert "__aqe_" in stored(anki_mw, note)[0]


@pytest.mark.parametrize("html", [False, True])
@pytest.mark.parametrize("seed", range(4))
def test_whatever_is_typed_around_an_edit_comes_out_as_typed(anki_mw, new_editor, seed: int, html: bool) -> None:
    """Keys at random moments before, while and after an edit is stored, against a text and a caret kept here."""
    chance = random.Random(seed)
    note, page = an_exchange(anki_mw, new_editor, f"new_editor_random_{seed}_{html}.wav", html=html)
    text, at, control = "word", 4, Qt.KeyboardModifier.ControlModifier
    pressed = []
    for turn in range(3):
        before = f"new_editor_random_{seed}_{html}.wav" if turn == 0 else sound_of(anki_mw, note)
        if turn:
            run_js(new_editor.web, "window.saving = 0; document.querySelector('[data-sae-command=slower]').click()")
        for _ in range(12):
            QTest.qWait(chance.choice((0, 0, 0, 20, 50, 120)))
            key = chance.choice(("abc", "x", "yz", "7", "Backspace", "Delete", "Left", "Right", "Home", "End", "Start"))
            pressed.append(key)
            if key == "Backspace":
                QTest.keyClick(page, Qt.Key.Key_Backspace)
                text, at = text[: max(0, at - 1)] + text[at:], max(0, at - 1)
            elif key == "Delete":
                QTest.keyClick(page, Qt.Key.Key_Delete)
                text = text[:at] + text[at + 1 :]
            elif key in ("Left", "Right"):
                QTest.keyClick(page, Qt.Key.Key_Left if key == "Left" else Qt.Key.Key_Right)
                at = max(0, at - 1) if key == "Left" else min(len(text), at + 1)
            elif key in ("Home", "End"):
                QTest.keyClick(page, Qt.Key.Key_Home if key == "Home" else Qt.Key.Key_End)
                at = 0 if key == "Home" else len(text)
            elif key == "Start":
                QTest.keyClick(page, Qt.Key.Key_Home, control)
                at = 0
            else:
                QTest.keyClicks(page, key)
                text, at = text[:at] + key + text[at:], at + len(key)
        wait_for_condition(lambda old=before: sound_of(anki_mw, note) != old, timeout=15.0, message="no edit")
        all_is_written(new_editor)
        a_moment(1.5)  # Anki's own save has its time, too, and moves the caret as well
        QTest.keyClick(page, Qt.Key.Key_End)
        at = len(text)
        pressed.append(f"= {text}")
        with suppress(TimeoutError):
            wait_for_condition(lambda now=text: stored(anki_mw, note)[1] == now, timeout=10.0)
        assert stored(anki_mw, note)[1] == text, pressed


def sound_of(anki_mw, note) -> str:
    return stored(anki_mw, note)[0].partition("[sound:")[2].partition("]")[0]
