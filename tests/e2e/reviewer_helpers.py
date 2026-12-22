"""Reviewer setup for E2E tests (ported from the original's e2e/reviewer_audio_editor_helpers.py)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js, wait_for_js_condition


def unique_name(prefix: str) -> str:
    return f"{prefix} {time.time_ns()}"


def reviewer_note(anki_mw, audio_filename: str, *, audio_field: str = "Back", css: str = "", answer: str | None = None):
    """A new note type Front/Back with the audio in ``audio_field``; returns (note, deck_id, field_ord)."""
    models = anki_mw.col.models
    notetype = models.new(unique_name("SAE E2E Reviewer"))
    models.add_field(notetype, models.new_field("Front"))
    models.add_field(notetype, models.new_field("Back"))
    template = models.new_template("Card 1")
    template["qfmt"] = "{{Front}}"
    template["afmt"] = answer or "{{FrontSide}}<hr id=answer>{{Back}}"
    notetype["css"] = css
    models.add_template(notetype, template)
    models.add(notetype)
    note = anki_mw.col.new_note(notetype)
    note["Front"] = "Prompt"
    note["Back"] = "Answer"
    note[audio_field] += f" [sound:{audio_filename}]"
    deck_id = anki_mw.col.decks.id(unique_name("SAE E2E Reviewer Deck"))
    assert deck_id is not None
    anki_mw.col.add_note(note, deck_id)
    return note, deck_id, ["Front", "Back"].index(audio_field)


def wait_for_deck_list(anki_mw) -> None:
    """The deck list asked for so far is drawn. A background job fetches it, and one that ends after the review page
    loaded would replace that page (both use the same web view). Such jobs run one after the other."""
    done = []
    anki_mw.taskman.run_in_background(lambda: None, done.append, uses_collection=True)
    wait_for_condition(lambda: bool(done), timeout=30.0, message="Anki did not finish drawing the deck list")


@contextmanager
def reviewer_page_load(reviewer) -> Iterator[None]:
    loaded = False

    def on_load_finished(ok: bool) -> None:
        nonlocal loaded
        loaded = loaded or ok

    reviewer.web.loadFinished.connect(on_load_finished)
    try:
        yield
        wait_for_condition(lambda: loaded, timeout=30.0, message="Anki Reviewer page did not finish loading")
    finally:
        reviewer.web.loadFinished.disconnect(on_load_finished)


def ensure_reviewer_ready(reviewer) -> None:
    """Anki's reviewer bootstrap is up and the question shows (re-shown once if the first render was lost)."""
    wait_for_js_condition(
        reviewer.web,
        'typeof _showQuestion === "function" && document.querySelector("#qa") !== null',
        lambda value: value is True,
        timeout=30.0,
    )
    expression = "document.body ? document.body.innerText.includes('Prompt') : false"
    try:
        wait_for_js_condition(reviewer.web, expression, lambda value: value is True, timeout=5.0)
    except TimeoutError:
        reviewer._showQuestion()
        wait_for_js_condition(reviewer.web, expression, lambda value: value is True, timeout=30.0)


def show_answer(reviewer) -> None:
    run_js(reviewer.web, "pycmd('ans')")
    wait_for_condition(lambda: reviewer.state == "answer", timeout=5.0, message="Reviewer did not reveal the answer")


def page_snapshot(web) -> object:
    return wait_for_js(web, "document.body ? document.body.outerHTML.slice(0, 2000) : ''", timeout=1.0)


def prepare_reviewer(anki_mw, filename: str, **note_options: str):
    """A real clip as MP3 on a card in review, its question showing: (reviewer, note, clip, field_ord)."""
    clip = real_mp3(anki_mw, filename)
    note, deck_id, field_ord = reviewer_note(anki_mw, filename, **note_options)
    if anki_mw.state != "deckBrowser":
        anki_mw.moveToState("deckBrowser")
    wait_for_deck_list(anki_mw)
    anki_mw.col.decks.select(deck_id)
    reviewer = anki_mw.reviewer
    with reviewer_page_load(reviewer):
        anki_mw.moveToState("review")
    wait_for_condition(
        lambda: reviewer.card is not None and reviewer.card.nid == note.id,
        timeout=30.0,
        message="Reviewer did not open the expected note",
    )
    ensure_reviewer_ready(reviewer)
    return reviewer, note, clip, field_ord


def wait_for_controls(web, count: int = 1) -> None:
    try:
        wait_for_js_condition(web, "document.querySelectorAll('.sae-controls').length", lambda n: n == count)
    except TimeoutError as exc:
        raise TimeoutError(f"{exc}; page={page_snapshot(web)!r}") from exc


def leave_review(anki_mw) -> None:
    if anki_mw.state != "deckBrowser":
        anki_mw.moveToState("deckBrowser")
    wait_for_deck_list(anki_mw)


def context_menu(reviewer):
    """The reviewer's menu as a right click builds it."""
    from aqt import gui_hooks
    from aqt.qt import QMenu

    menu = QMenu(reviewer.mw)
    reviewer._addMenuItems(menu, reviewer._contextMenu())
    gui_hooks.reviewer_will_show_context_menu(reviewer, menu)
    menu.aboutToShow.emit()
    return menu


def menu_action(menu, label: str):
    labels = [action.text() for action in menu.actions()]
    assert labels.count(label) == 1, labels
    return next(action for action in menu.actions() if action.text() == label)
