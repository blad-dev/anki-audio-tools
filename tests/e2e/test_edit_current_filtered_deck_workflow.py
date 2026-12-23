"""Edit Current, opened from a card reviewed in a filtered deck, gets audio controls (F-FLD-05).

Ported from the original's e2e/test_edit_current_filtered_deck_workflow.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import aqt
import pytest

from tests.e2e.browser_helpers import no_keys_held
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import generate_tone, wait_for_condition, wait_for_js, wait_for_js_condition
from tests.e2e.reviewer_helpers import (
    ensure_reviewer_ready,
    reviewer_note,
    reviewer_page_load,
    show_answer,
    unique_name,
    wait_for_deck_list,
)

pytestmark = [pytest.mark.allow_native_playback(reviewer=True), pytest.mark.shared_desktop]


def _create_filtered_deck_for_note(anki_mw, note, *, reschedule: bool) -> int:
    deck = anki_mw.col.sched.get_or_create_filtered_deck(0)
    deck.name = unique_name("SAE E2E Filtered Reviewer Deck")
    deck.config.reschedule = reschedule
    del deck.config.search_terms[:]
    deck.config.search_terms.add(search=f"nid:{note.id}", limit=1, order=5)
    return int(anki_mw.col.sched.add_or_update_filtered_deck(deck).id)


def _open_filtered_reviewer_for_note(anki_mw, note, deck_id: int):
    if anki_mw.state != "deckBrowser":
        anki_mw.moveToState("deckBrowser")
    anki_mw.col.decks.select(deck_id)
    anki_mw.col.sched.reset()
    reviewer = anki_mw.reviewer
    wait_for_deck_list(anki_mw)
    with reviewer_page_load(reviewer):
        anki_mw.moveToState("review")
    wait_for_condition(lambda: anki_mw.state == "review", timeout=10.0, message="Anki did not enter review state")
    wait_for_condition(
        lambda: reviewer.card is not None and reviewer.card.nid == note.id and int(reviewer.card.did) == deck_id,
        timeout=15.0,
        message="Reviewer did not load the expected filtered-deck card",
    )
    ensure_reviewer_ready(reviewer)
    return reviewer


def _open_edit_current_from_reviewer_link(reviewer, note):
    with no_keys_held("aqt.main"):
        reviewer._linkHandler("edit")
    edit_current = aqt.dialogs._dialogs["EditCurrent"][1]
    wait_for_condition(
        lambda: edit_current.editor.note is not None and edit_current.editor.note.id == note.id,
        timeout=10.0,
        message="Edit Current dialog did not load the reviewed note",
    )
    return edit_current


def _close_edit_current(edit_current) -> None:
    edit_current.cleanup()
    edit_current.close()


def _cleanup_filtered_deck(anki_mw, deck_id: int) -> None:
    anki_mw.moveToState("deckBrowser")
    anki_mw.col.sched.empty_filtered_deck(deck_id)
    anki_mw.col.decks.remove([deck_id])
    anki_mw.col.sched.reset()


def _install_delayed_edit_current_fields_hook(delay_ms: int = 1250):
    """Anki's setFields runs ``delay_ms`` late in Edit Current, once: the fields render after our bootstrap."""
    from aqt import gui_hooks

    injection_count = 0

    def _delay_set_fields(js: str, _note, editor) -> str:
        nonlocal injection_count
        if getattr(getattr(editor, "editorMode", None), "name", "") != "EDIT_CURRENT":
            return js
        updated = js.replace(
            "setFields(",
            f"""
            (() => {{
              const saeOriginalSetFields = setFields;
              setFields = (...args) => {{
                window.setTimeout(() => saeOriginalSetFields(...args), {int(delay_ms)});
                setFields = saeOriginalSetFields;
              }};
            }})();
            setFields(""",
            1,
        )
        injection_count += int(updated != js)
        return updated

    gui_hooks.editor_will_load_note.append(_delay_set_fields)

    def remove_and_assert_injected() -> None:
        gui_hooks.editor_will_load_note.remove(_delay_set_fields)
        assert injection_count == 1, (
            f"delayed Edit Current sentinel must rewrite exactly one setFields call; rewrote {injection_count}"
        )

    return remove_and_assert_injected


def _wait_for_edit_current_audio_controls(edit_current, field_ord: int) -> None:
    selector = button_selector("play", field_ord)
    try:
        wait_for_js_condition(
            edit_current.editor.web,
            f"document.querySelector({json.dumps(selector)}) !== null",
            lambda value: value is True,
            timeout=10.0,
        )
    except TimeoutError as exc:
        diagnostics = wait_for_js(
            edit_current.editor.web,
            """
            (() => ({
              controls: document.querySelectorAll('.sae-controls').length,
              fieldContainers: Array.from(document.querySelectorAll('.field-container')).map((node) => ({
                index: node.getAttribute('data-index'),
                text: node.textContent,
              })),
              body: document.body ? document.body.outerHTML.slice(0, 2000) : '',
            }))()
            """,
            timeout=1.0,
        )
        raise TimeoutError(f"{exc}; diagnostics={diagnostics!r}") from exc


@pytest.mark.parametrize("reschedule", [True, False])
@pytest.mark.parametrize("review_side", ["question", "answer"])
def test_edit_current_from_filtered_deck_shows_audio_controls(anki_mw, reschedule: bool, review_side: str) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "filtered_edit_current_source.wav"
    generate_tone(source, 0.5)
    note, _original_deck_id, field_ord = reviewer_note(anki_mw, source.name)
    filtered_deck_id = _create_filtered_deck_for_note(anki_mw, note, reschedule=reschedule)
    edit_current = None
    try:
        reviewer = _open_filtered_reviewer_for_note(anki_mw, note, filtered_deck_id)
        if review_side == "answer":
            show_answer(reviewer)
        edit_current = _open_edit_current_from_reviewer_link(reviewer, note)
        _wait_for_edit_current_audio_controls(edit_current, field_ord)
    finally:
        if edit_current is not None:
            _close_edit_current(edit_current)
        _cleanup_filtered_deck(anki_mw, filtered_deck_id)


def test_edit_current_from_filtered_deck_recovers_when_fields_render_late(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "filtered_edit_current_delayed_fields_source.wav"
    generate_tone(source, 0.5)
    note, _original_deck_id, field_ord = reviewer_note(anki_mw, source.name)
    filtered_deck_id = _create_filtered_deck_for_note(anki_mw, note, reschedule=True)
    remove_hook = _install_delayed_edit_current_fields_hook()
    edit_current = None
    try:
        reviewer = _open_filtered_reviewer_for_note(anki_mw, note, filtered_deck_id)
        edit_current = _open_edit_current_from_reviewer_link(reviewer, note)
        _wait_for_edit_current_audio_controls(edit_current, field_ord)
    finally:
        remove_hook()
        if edit_current is not None:
            _close_edit_current(edit_current)
        _cleanup_filtered_deck(anki_mw, filtered_deck_id)
