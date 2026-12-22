"""Reviewer setup for E2E tests (ported from the original's e2e/reviewer_audio_editor_helpers.py).

Only what Edit Current needs; the reviewer's own audio controls come with M5.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js, wait_for_js_condition


def unique_name(prefix: str) -> str:
    return f"{prefix} {time.time_ns()}"


def reviewer_note(anki_mw, audio_filename: str):
    """A new note type Front/Back with the audio in Back; returns (note, deck_id, field_ord)."""
    models = anki_mw.col.models
    notetype = models.new(unique_name("SAE E2E Reviewer"))
    models.add_field(notetype, models.new_field("Front"))
    models.add_field(notetype, models.new_field("Back"))
    template = models.new_template("Card 1")
    template["qfmt"] = "{{Front}}"
    template["afmt"] = "{{FrontSide}}<hr id=answer>{{Back}}"
    models.add_template(notetype, template)
    models.add(notetype)
    note = anki_mw.col.new_note(notetype)
    note["Front"] = "Prompt"
    note["Back"] = f"Answer [sound:{audio_filename}]"
    deck_id = anki_mw.col.decks.id(unique_name("SAE E2E Reviewer Deck"))
    assert deck_id is not None
    anki_mw.col.add_note(note, deck_id)
    return note, deck_id, 1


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
