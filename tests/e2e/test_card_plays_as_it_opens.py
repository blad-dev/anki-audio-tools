"""A card opened in the browser plays its sounds by itself, without a click anywhere (SPEC C57)."""

from __future__ import annotations

import shutil

import aqt.editor
import pytest
from PyQt6.QtTest import QTest

from tests.e2e.browser_helpers import close_browser, open_browser, select_one
from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import basic_audio_note, open_editor, wait_for_single_controls
from tests.e2e.helpers import wait_for_js_condition
from tests.e2e.playback_helpers import configure, wait_for_playback

# The file of every sound that has started on this page, from now on.
HEARD = """(() => { if (!window.__heard) { window.__heard = []; const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    const name = decodeURIComponent((this.getAttribute("src") ?? "").split("/").pop());
    return play.call(this).then((done) => { __heard.push(name); return done; }); }; } return __heard; })()"""


def _notes(anki_mw, *names: str):
    source = real_mp3(anki_mw)
    notes = []
    for name in names:
        shutil.copyfile(source, source.with_name(name))
        notes.append(basic_audio_note(anki_mw, name))
    return notes


KINDS = [
    "classic",
    pytest.param("new", marks=pytest.mark.skipif(not hasattr(aqt.editor, "NewEditor"), reason="no such")),
]


@pytest.fixture(params=KINDS)
def browse(anki_mw, request):
    """Anki's browser on these notes, with its classic or its new editor."""
    opened = []

    def browser_on(notes, **config):
        configure(anki_mw, **{"play_on_open": True, **config})
        opened.append(open_browser(anki_mw, tuple(notes), new_editor=request.param == "new"))
        return opened[-1]

    yield browser_on
    for browser in opened:
        close_browser(browser)


def _playing(browser, name: str) -> None:
    wait_for_playback(browser.editor, lambda state: state["src"] == name and state["state"] == "playing")


def test_each_card_plays_once_and_silences_the_one_before(anki_mw, browse) -> None:
    first, second = _notes(anki_mw, "opens_one.mp3", "opens_two.mp3")
    browser = browse([first, second])
    select_one(browser, first.card_ids()[0])
    _playing(browser, "opens_one.mp3")
    wait_for_js_condition(browser.editor.web, HEARD, lambda heard: heard is not None)
    select_one(browser, second.card_ids()[0])
    _playing(browser, "opens_two.mp3")
    wait_for_playback(browser.editor, lambda state: state["state"] == "stopped")
    QTest.qWait(400)
    wait_for_js_condition(browser.editor.web, HEARD, lambda heard: heard == ["opens_two.mp3"])


def test_the_other_card_of_the_note_plays_too_and_several_cards_are_silent(anki_mw, browse) -> None:
    source = real_mp3(anki_mw)
    note = anki_mw.col.new_note(anki_mw.col.models.by_name("Basic (and reversed card)"))
    note["Front"], note["Back"] = f"a [sound:{source.name}]", "b"
    anki_mw.col.add_note(note, anki_mw.col.decks.id("Default"))
    browser = browse([note])
    one, other = note.card_ids()
    select_one(browser, one)
    _playing(browser, source.name)
    wait_for_playback(browser.editor, lambda state: state["state"] == "stopped")
    select_one(browser, other)
    _playing(browser, source.name)
    browser.table.select_all()
    wait_for_js_condition(
        browser.editor.web,
        "[...document.querySelectorAll('.sae-controls audio')].every((audio) => audio.paused)",
        lambda silent: silent is True,
    )


@pytest.mark.parametrize("why", ["turned off", "preview"])
def test_it_is_silent_when(anki_mw, browse, monkeypatch, why: str) -> None:
    first, second = _notes(anki_mw, "silent_one.mp3", "silent_two.mp3")
    browser = browse([first, second])
    if why == "preview":
        monkeypatch.setattr(browser, "_previewer", object())
        monkeypatch.setattr(browser, "_renderPreview", lambda: None)
    else:
        configure(anki_mw, play_on_open=False)
    select_one(browser, second.card_ids()[0])
    wait_for_playback(browser.editor, lambda state: state["src"] is not None or state["state"] == "stopped")
    wait_for_js_condition(browser.editor.web, HEARD, lambda heard: heard is not None)
    select_one(browser, first.card_ids()[0])
    QTest.qWait(800)
    wait_for_js_condition(browser.editor.web, HEARD, lambda heard: heard == [])
    monkeypatch.undo()


def test_the_window_that_edits_a_card_is_silent(anki_mw) -> None:
    [note] = _notes(anki_mw, "edited.mp3")
    anki_mw.addonManager.writeConfig(ADDON_NUMERIC_ID, anki_mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID))
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, "edited.mp3")
        QTest.qWait(600)
        wait_for_playback(editor, lambda state: state["state"] == "stopped")
    finally:
        editor.set_note(None)
        parent.close()
