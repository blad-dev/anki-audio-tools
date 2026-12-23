"""Which fields get the audio editor on a card's answer, and where (F-REV-01, F-REV-02)."""

from __future__ import annotations

import re

import pytest
from snappy_audio_editor import sound_refs
from snappy_audio_editor.editor_mount import audio_fields
from snappy_audio_editor.review_targets import fields_on_side, fields_with_button, filter_html, placed_text, renumbered

NAMES = ["Front", "Back"]


def test_the_filter_shows_a_button_for_a_field_with_audio() -> None:
    html = filter_html("[sound:a.mp3]", "Back", NAMES)
    assert re.search(r'<button[^>]*>Show audio editor</button><div data-sae-place="1"></div>$', html)
    assert fields_with_button(html) == {1}


@pytest.mark.parametrize("text", ["", "no audio", "[sound:film.mp4]"])
def test_the_filter_shows_nothing_without_audio(text: str) -> None:
    assert filter_html(text, "Back", NAMES) == ""


def test_the_filter_twice_or_on_no_field() -> None:
    once = filter_html("[sound:a.mp3]", "Back", NAMES)
    assert filter_html(once, "Back", NAMES) == once
    assert filter_html("[sound:a.mp3]", "Gone", NAMES) == ""


def test_fields_whose_audio_the_answer_plays() -> None:
    found = audio_fields(["[sound:q.mp3]", "[sound:a.mp3][sound:b.mp3]", "[sound:c.mp3]"])
    assert fields_on_side(found, "[anki:play:a:0]", ["b.mp3"]) == {1}
    assert fields_on_side(found, "[sound:q.mp3]", ["c.mp3"]) == {2}


def test_audio_left_in_the_text_counts_when_anki_plays_none() -> None:
    found = audio_fields(["[sound:q.mp3]", "[sound:a [1].mp3]"])
    assert fields_on_side(found, "<b>[sound:a [1].mp3]</b>", []) == {1}
    assert fields_on_side(found, '<audio src="q.mp3">', []) == {0}
    assert fields_on_side(found, "nothing", []) == set()


def test_a_file_in_two_fields_belongs_to_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    assert fields_on_side(audio_fields(["[sound:a.mp3]", "[sound:a.mp3]"]), "", ["a.mp3"]) == {0}
    two = audio_fields(["[sound:A.mp3]", "[sound:a.mp3]"])
    monkeypatch.setattr(sound_refs.platform, "system", lambda: "Linux")
    assert fields_on_side(two, "", ["A.mp3", "a.mp3"]) == {0, 1}
    monkeypatch.setattr(sound_refs.platform, "system", lambda: "Windows")
    assert fields_on_side(two, "", ["a.MP3"]) == {0}


def test_places_carry_the_sessions_token_and_a_button_stands_for_its_field() -> None:
    text = f"x{filter_html('[sound:a.mp3]', 'Back', NAMES)}"
    placed = placed_text(text, "7", {0, 1})
    assert 'data-sae-open="7-1"' in placed
    assert placed.endswith('<div id="sae-7-0"></div>')
    assert "sae-7-1" not in placed.replace('data-sae-open="7-1"', "")


def test_a_button_whose_field_lost_its_audio_stays_dead() -> None:
    text = filter_html("[sound:a.mp3]", "Back", NAMES)
    assert placed_text(text, "7", set()) == text


def test_a_file_of_the_first_field_is_not_given_again_after_other_fields() -> None:
    found = audio_fields(["[sound:a.mp3]", "[sound:b.mp3]", "[sound:a.mp3]"])
    assert fields_on_side(found, "", ["a.mp3", "b.mp3"]) == {0, 1}


def test_each_field_without_a_button_gets_a_place_at_the_end() -> None:
    assert placed_text("x", "7", {2, 0}) == 'x<div id="sae-7-0"></div><div id="sae-7-2"></div>'


def test_the_places_on_screen_go_to_the_session_that_follows() -> None:
    """Its effect is in the e2e test of Settings on a card; here is what the page gets."""
    assert renumbered("7", "12") == (
        "for(const name of ['id','data-sae-open','data-sae-place']){const old=(name==='id'?'sae-':'')+'7-';"
        'for(const node of document.querySelectorAll(`[${name}^="${old}"]`))'
        "node.setAttribute(name,node.getAttribute(name).replace('7-','12-'))}"
    )
