"""Tooltips, the Help panel, error help links and the Play popover's save button, in real Anki (F-STA, F-SPL-04).

The original had no e2e scenario for these; they are checked here with a real pointer, because a page sees fewer mouse
events over a disabled button.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_single_controls
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure

TOOLTIP = "document.querySelector('.sae-tooltip:not([hidden])')?.textContent ?? null"
SITE = "https://ganqqwerty.github.io/anki-audio-tools/"


@pytest.fixture
def opened_links(monkeypatch):
    """The addresses Anki would open in the user's browser."""
    import aqt.url_schemes

    links: list[str] = []
    monkeypatch.setattr(aqt.url_schemes, "open_url_if_supported_scheme", lambda url: links.append(url.toString()))
    return links


def _open(anki_mw, name: str):
    source = Path(anki_mw.col.media.dir()) / name
    generate_tone(source, 1.0)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, name))
    wait_for_single_controls(editor, name)
    return editor, parent


def test_a_disabled_button_shows_its_tooltip_with_the_reason_under_a_real_pointer(anki_mw) -> None:
    editor, parent = _open(anki_mw, "editor_tooltip_source.wav")
    try:
        trusted_pointer_to_selector(editor.web, button_selector("show-file"), click=False)
        wait_for_js_condition(
            editor.web, TOOLTIP, lambda text: text == "Folder\nShow the current audio file in its folder", 5.0
        )
        # The helper refuses disabled targets; the split button around Undo has its centre on Undo.
        undo = '.sae-controls[data-sae-ord="0"] [data-sae-split="undo"]'
        assert wait_for_js_condition(
            editor.web,
            f"(r => document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('button').disabled)"
            f"(document.querySelector({json.dumps(undo)}).getBoundingClientRect())",
            lambda value: value is not None,
        )
        trusted_pointer_to_selector(editor.web, undo, click=False)
        start, reason = "Undo\nUndo the last action and restore the previous file (", ")\n\nNothing to undo yet"
        wait_for_js_condition(  # between them the shortcut, as the system writes it
            editor.web, TOOLTIP, lambda text: text and text.startswith(start) and text.endswith(reason), 5.0
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_an_edit_shows_no_tooltip_at_a_pointer_that_rests_on_the_button_clicked_before(anki_mw) -> None:
    """The edit disables that button and takes its focus; its tooltip flashed up for as long as the edit took."""
    editor, parent = _open(anki_mw, "editor_tooltip_edit_source.wav")
    try:
        trusted_pointer_to_selector(editor.web, button_selector("play"), click=False)
        wait_for_js_condition(editor.web, TOOLTIP, lambda text: text and text.startswith("Play"), 5.0)
        for name in ("Pause", "Play"):  # played and paused; a slow machine still has a click on its way after the call
            trusted_pointer_to_selector(editor.web, button_selector("play"), click=True)
            label = f"document.querySelector({button_selector('play')!r}).textContent.trim()"
            wait_for_js_condition(editor.web, label, lambda text, name=name: text == name, 5.0)
        # The focus alone may show it, where the system's pointer is not over the window; a key hides it.
        run_js(editor.web, f"document.querySelector({button_selector('play')!r}).focus()")
        run_js(editor.web, "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Shift' }))")
        run_js(
            editor.web,
            """
            window.__shown = [];
            const bubble = document.querySelector('.sae-tooltip');
            new MutationObserver(() => { if (!bubble.hidden) window.__shown.push(bubble.textContent); })
              .observe(bubble, { attributes: true, childList: true });
            """,
        )
        run_js(editor.web, f"document.querySelector({button_selector('slower')!r}).click()")
        wait_for_js_condition(editor.web, "document.querySelector('.sae-status').textContent", bool, 10.0)
        wait_for_js_condition(
            editor.web, f"document.querySelector({button_selector('play')!r}).disabled", lambda off: off is False, 10.0
        )
        assert wait_for_js_condition(editor.web, "JSON.stringify(window.__shown)", bool, 5.0) == "[]"
    finally:
        editor.set_note(None)
        parent.close()


def test_help_and_video_links_open_in_the_browser_and_the_editor_stays(anki_mw, opened_links) -> None:
    editor, parent = _open(anki_mw, "editor_help_source.wav")
    try:
        click_selector(editor.web, ".sae-help", timeout=5.0)
        click_selector(editor.web, ".sae-help-body .sae-help-video", timeout=5.0)
        wait_for_condition(lambda: opened_links == [f"{SITE}go/video-play/"], timeout=5.0, message="No link opened")
        token = json.dumps("AQE-GRAPH-001")
        run_js(
            editor.web,
            "__snappy.receive({type: 'status', note: __snappy.note, ord: 0, kind: 'error',"
            f" text: 'Failed.', code: {token}}})",
        )
        click_selector(editor.web, ".sae-status a", timeout=5.0)
        wait_for_condition(
            lambda: opened_links[1:] == [f"{SITE}errors/AQE-GRAPH-001/"], timeout=5.0, message="No help page opened"
        )
        wait_for_js_condition(editor.web, "!!document.querySelector('.sae-help-body')", lambda shown: shown is True)
    finally:
        editor.set_note(None)
        parent.close()


def test_the_play_popover_saves_repeat_and_the_pause_as_defaults(anki_mw) -> None:
    configure(anki_mw, repeat_playback_by_default=True, repeat_pause_seconds=0)
    editor, parent = _open(anki_mw, "editor_play_defaults_source.wav")
    try:
        click_selector(editor.web, '.sae-controls[data-sae-ord="0"] [data-sae-menu="play"]', timeout=5.0)
        click_selector(editor.web, "[data-sae-repeat]", timeout=5.0)
        click_selector(editor.web, '[data-testid="sae-split-0-play-preset-2"]', timeout=5.0)
        click_selector(editor.web, '[data-testid="sae-split-0-play-save-default"]', timeout=5.0)

        def saved() -> bool:
            config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
            return (config["repeat_playback_by_default"], config["repeat_pause_seconds"]) == (False, 2)

        wait_for_condition(saved, timeout=5.0, message="Play defaults were not saved")
        editor.set_note(None)
        editor.set_note(basic_audio_note(anki_mw, "editor_play_defaults_source.wav"))
        state = "(s => s && [s.repeat, s.pause])(window.__snappyTest?.playback(0))"
        wait_for_js_condition(editor.web, state, lambda value: value == [False, 2], 10.0)
    finally:
        editor.set_note(None)
        parent.close()
