"""The audio editor on the answer side in review (F-REV-01, F-REV-03, F-REV-04, F-ENT-04, F-ENT-06)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.dialog_helpers import save_settings, settings_dialog, tools_menu
from tests.e2e.editor_helpers import button_selector, sound_filename, status_js
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import (
    click_selector,
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure, wait_for_playback
from tests.e2e.reviewer_css_helpers import differences_on_hostile_card
from tests.e2e.reviewer_helpers import (
    context_menu,
    leave_review,
    menu_action,
    prepare_reviewer,
    show_answer,
    wait_for_controls,
)

pytestmark = [pytest.mark.allow_native_playback(reviewer=True), pytest.mark.shared_desktop]

HIDE, SHOW = "Hide audio editor", "Show audio editor"


def _field(anki_mw, note, ord_: int) -> str:
    return sound_filename(anki_mw.col.get_note(note.id).fields[ord_])


def _faster(reviewer, anki_mw, note, clip: Path, ord_: int) -> str:
    before = _field(anki_mw, note, ord_)
    trusted_pointer_to_selector(reviewer.web, button_selector("faster", ord_), click=True)
    wait_for_condition(lambda: _field(anki_mw, note, ord_) != before, timeout=10.0, message="The note kept its audio")
    name = _field(anki_mw, note, ord_)
    assert (clip.parent / name).is_file()
    return name


def test_reviewer_audio_editor_answer_workflow(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, clip, ord_ = prepare_reviewer(anki_mw, "reviewer_workflow.mp3")
    original = clip.read_bytes()
    wait_for_controls(reviewer.web, 0)
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    widths = wait_for_js(
        reviewer.web,
        "(c => [c.getBoundingClientRect().width, c.parentElement.getBoundingClientRect().width])"
        "(document.querySelector('.sae-controls'))",
    )
    assert abs(widths[0] - widths[1]) <= 1

    for menu in (lambda: context_menu(reviewer), lambda: _tools(anki_mw)):
        menu_action(menu(), HIDE).trigger()
        wait_for_controls(reviewer.web, 0)
        menu_action(menu(), SHOW).trigger()
        wait_for_controls(reviewer.web)

    card_id = reviewer.card.id
    name = _faster(reviewer, anki_mw, note, clip, ord_)
    assert reviewer.card.id == card_id
    assert reviewer.state == "answer"
    assert clip.read_bytes() == original
    # The toolbar stays and plays the new file, and so does the card.
    wait_for_playback(reviewer, lambda state: state["state"] == "playing", ord_)
    assert wait_for_js(reviewer.web, status_js(ord_))
    wait_for_condition(
        lambda: [tag.filename for tag in reviewer.card.answer_av_tags()] == [name],
        timeout=5.0,
        message="The card still plays the old file",
    )
    click_selector(reviewer.web, button_selector("undo", ord_))
    wait_for_condition(lambda: _field(anki_mw, note, ord_) == clip.name, message="Undo did not restore the file")

    menu_action(context_menu(reviewer), HIDE).trigger()
    wait_for_controls(reviewer.web, 0)
    configure(anki_mw, enable_reviewer_editor=False)
    action = menu_action(context_menu(reviewer), SHOW)
    assert action.isEnabled()
    action.trigger()
    wait_for_controls(reviewer.web)
    assert (anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID) or {})["enable_reviewer_editor"] is False
    menu_action(context_menu(reviewer), HIDE).trigger()
    wait_for_controls(reviewer.web, 0)
    configure(anki_mw, enable_reviewer_editor=True)
    menu_action(context_menu(reviewer), SHOW).trigger()  # as Anki starts, for the tests after this one
    wait_for_controls(reviewer.web)
    leave_review(anki_mw)


def _tools(anki_mw):
    menu = tools_menu(anki_mw)
    menu.aboutToShow.emit()
    return menu


def test_a_cards_own_css_changes_nothing_of_the_controls(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, _note, _clip, ord_ = prepare_reviewer(anki_mw, "reviewer_css.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    root = f'.sae-controls[data-sae-ord="{ord_}"]'
    click_selector(reviewer.web, button_selector("graph", ord_))
    wait_for_track(reviewer, ord_=ord_)
    click_selector(reviewer.web, f"{root} .sae-help")
    for kind in ("play", "remove-pauses", "graph", "reduce-size"):
        click_selector(reviewer.web, f'{root} [data-sae-menu="{kind}"]')
        wait_for_js_condition(reviewer.web, f"document.querySelector('.sae-popover')?.dataset.kind === '{kind}'")
        run_js(reviewer.web, "window.__settled = false; setTimeout(() => { window.__settled = true; }, 300)")
        wait_for_js_condition(reviewer.web, "window.__settled")  # nothing moves any more
        assert "\n".join(differences_on_hostile_card(reviewer.web)) == ""
        run_js(reviewer.web, f"document.querySelector('{root} [data-sae-menu=\"{kind}\"]').click()")
    faster = f"document.querySelector({button_selector('faster', ord_)!r})"
    run_js(reviewer.web, f"{faster}.dispatchEvent(new PointerEvent('pointerover', {{ bubbles: true }}))")
    wait_for_js_condition(reviewer.web, "document.querySelector('.sae-tooltip')?.hidden === false")
    assert "\n".join(differences_on_hostile_card(reviewer.web)) == ""
    leave_review(anki_mw)


def test_answering_the_card_drops_an_edit_still_running(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, clip, ord_ = prepare_reviewer(anki_mw, "reviewer_answered.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    files = set(clip.parent.iterdir())
    run_js(
        reviewer.web,
        f"document.querySelector({button_selector('faster', ord_)!r}).click(); pycmd('ease3')",
    )
    wait_for_condition(lambda: reviewer.state != "answer" or reviewer.card is None, message="The card was not answered")
    wait_for_js(reviewer.web, "1")
    wait_for_controls(reviewer.web, 0)
    leave_review(anki_mw)
    assert _field(anki_mw, note, ord_) == clip.name
    assert set(clip.parent.iterdir()) == files


def test_a_note_edited_elsewhere_shows_its_new_audio(anki_mw) -> None:
    from aqt.operations.note import update_note

    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, clip, ord_ = prepare_reviewer(anki_mw, "reviewer_elsewhere.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    other = clip.with_name("reviewer_other.mp3")
    other.write_bytes(clip.read_bytes())
    edited = anki_mw.col.get_note(note.id)
    edited.fields[ord_] = f"Answer [sound:{other.name}]"
    update_note(parent=anki_mw, note=edited).run_in_background()
    wait_for_condition(
        lambda: reviewer._refresh_needed or reviewer.card.note().fields[ord_] == edited.fields[ord_],
        message="Anki did not notice the change",
    )
    reviewer.refresh_if_needed()  # what Anki does once its window has the focus, which it has not offscreen
    wait_for_js_condition(
        reviewer.web, "document.querySelector('.sae-controls')?.dataset.saeSource", lambda name: name == other.name
    )
    leave_review(anki_mw)


def test_an_edit_keeps_what_was_changed_in_the_note_since_the_card_came(anki_mw) -> None:
    """Edit Current or the Browser may have changed the note, which the reviewer reads again only later."""
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, clip, ord_ = prepare_reviewer(anki_mw, "reviewer_changed_elsewhere.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    elsewhere = anki_mw.col.get_note(note.id)
    elsewhere.fields[ord_] += " changed elsewhere"
    anki_mw.col.update_note(elsewhere)

    name = _faster(reviewer, anki_mw, note, clip, ord_)

    text = anki_mw.col.get_note(note.id).fields[ord_]
    assert "changed elsewhere" in text and name in text
    leave_review(anki_mw)


def test_the_toolbar_works_on_after_settings_were_saved(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, clip, ord_ = prepare_reviewer(anki_mw, "reviewer_settings.mp3")
    show_answer(reviewer)
    wait_for_controls(reviewer.web)
    click_selector(reviewer.web, button_selector("settings", ord_), timeout=5.0)
    wait_for_condition(lambda: settings_dialog() is not None, message="Settings did not open")
    dialog = settings_dialog()
    click_selector(dialog, '[data-testid="repeat-playback-by-default"]', timeout=5.0)
    save_settings(dialog)
    wait_for_js_condition(reviewer.web, status_js(ord_), lambda text: text == "Closed settings.")
    _faster(reviewer, anki_mw, note, clip, ord_)
    leave_review(anki_mw)
