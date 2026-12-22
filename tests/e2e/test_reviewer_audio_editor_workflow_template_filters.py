"""``{{aqe-audio-panel:Field}}`` in a card template (F-REV-02), and what adds it (F-ENT-07)."""

from __future__ import annotations

import pytest

from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import click_selector, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.e2e.reviewer_helpers import leave_review, prepare_reviewer, show_answer, wait_for_controls

pytestmark = [pytest.mark.allow_native_playback(reviewer=True), pytest.mark.shared_desktop]

TRIGGER = "document.querySelectorAll('.sae-review-open').length"


def _open_and_check(reviewer, ord_: int, after: str) -> None:
    """The button opens the toolbar in its own place: right after ``after``, the text before it on the card."""
    wait_for_js_condition(reviewer.web, TRIGGER, lambda count: count == 1)
    click_selector(reviewer.web, ".sae-review-open")
    wait_for_controls(reviewer.web)
    wait_for_js_condition(reviewer.web, f"document.querySelector({button_selector('play', ord_)!r}) !== null")
    wait_for_js_condition(reviewer.web, "document.activeElement.closest('.sae-controls') !== null")
    assert wait_for_js(reviewer.web, TRIGGER) == 0
    before = wait_for_js(
        reviewer.web,
        "document.querySelector('.sae-controls').previousElementSibling.previousSibling?.textContent ?? null",
    )
    assert before == after


def test_reviewer_audio_panel_template_filter_opens_controls(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, _note, _clip, ord_ = prepare_reviewer(
        anki_mw, "reviewer_filter.mp3", answer="{{FrontSide}}<hr id=answer>Here:{{aqe-audio-panel:Back}} after"
    )
    show_answer(reviewer)
    wait_for_js_condition(reviewer.web, TRIGGER, lambda count: count == 1)
    wait_for_controls(reviewer.web, 0)
    _open_and_check(reviewer, ord_, "Here:")
    leave_review(anki_mw)


def test_reviewer_audio_panel_template_filter_opens_front_field_controls(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, _note, _clip, ord_ = prepare_reviewer(
        anki_mw,
        "reviewer_filter_front.mp3",
        audio_field="Front",
        answer="{{FrontSide}}<hr id=answer>Here:{{aqe-audio-panel:Front}}{{Back}}",
    )
    show_answer(reviewer)
    _open_and_check(reviewer, ord_, "Here:")
    leave_review(anki_mw)


def test_reviewer_audio_panel_template_filter_ignores_disabled_setting(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=False)
    reviewer, _note, _clip, ord_ = prepare_reviewer(
        anki_mw, "reviewer_filter_off.mp3", answer="{{FrontSide}}<hr id=answer>Here:{{aqe-audio-panel:Back}}{{Back}}"
    )
    show_answer(reviewer)
    _open_and_check(reviewer, ord_, "Here:")
    leave_review(anki_mw)


def test_card_templates_window_adds_the_filter(anki_mw, monkeypatch) -> None:
    from aqt.clayout import CardLayout
    from aqt.qt import QDialog, QLabel, QListWidget, QPushButton

    note = anki_mw.col.new_note(anki_mw.col.models.by_name("Basic"))
    window = CardLayout(anki_mw, note)
    try:
        hint = window.findChild(QLabel, "snappyTemplateHint")
        assert "{{aqe-audio-panel:FieldName}}" in hint.text()
        layout = window.tform.verticalLayout
        assert layout.indexOf(hint) + 1 == layout.indexOf(window.tform.edit_area)
        add = window.findChild(QPushButton, "snappyTemplateAdd")
        window.tform.style_button.click()
        assert add.isHidden()
        window.tform.back_button.click()
        assert not add.isHidden()

        def pick_second(dialog) -> int:
            dialog.findChild(QListWidget).setCurrentRow(1)
            return 1

        monkeypatch.setattr(QDialog, "exec", pick_second)
        add.click()
        assert window.tform.edit_area.toPlainText().endswith("\n{{aqe-audio-panel:Back}}\n")
        assert window.change_tracker.changed()
    finally:
        monkeypatch.setattr(window.change_tracker, "changed", lambda: False)
        window.reject()
