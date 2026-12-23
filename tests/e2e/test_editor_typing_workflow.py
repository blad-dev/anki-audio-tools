"""Text the user is still typing survives an edit: Anki's page saves a field only 600 ms after the last key."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.helpers import generate_tone, run_js, wait_for_condition, wait_for_js_condition


def _editable(ord_: int) -> str:
    field = f'.field-container[data-index="{ord_}"] .rich-text-editable'
    return f"document.querySelector({json.dumps(field)})?.shadowRoot?.querySelector('anki-editable')"


def _type(ord_: int, text: str) -> str:
    """JS that types ``text`` at the end of a field, as the keyboard does."""
    return f"""
    {{
      const editable = {_editable(ord_)};
      editable.focus();
      const root = editable.getRootNode(), selection = root.getSelection?.() ?? getSelection();
      selection.selectAllChildren(editable);
      selection.collapseToEnd();
      document.execCommand('insertText', false, {json.dumps(text)});
    }}
    """


def _settle(editor) -> None:
    """Past the page's late save."""
    run_js(editor.web, "window.__settled = false; setTimeout(() => { window.__settled = true; }, 900)")
    wait_for_js_condition(editor.web, "window.__settled")


def _click(command: str) -> str:
    return f"document.querySelector({json.dumps(button_selector(command))}).click();"


@pytest.mark.parametrize("ord_", [0, 1], ids=["the-audio-field", "another-field"])
@pytest.mark.parametrize("when", ["before-undo", "during-an-edit"])
def test_text_just_typed_survives(anki_mw, when: str, ord_: int) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = f"editor_typing_{when}_{ord_}.wav"
    generate_tone(media_dir / source, 1.0)
    note = basic_audio_note(anki_mw, source)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source)
        wait_for_js_condition(editor.web, f"!!{_editable(1)}")
        if when == "before-undo":
            made = click_and_wait_for_new_file(editor, note, media_dir, "faster", source)
            wait_for_single_controls(editor, made)
            wait_for_js_condition(editor.web, f"{_editable(0)}.textContent.includes({json.dumps(made)})")
            wait_for_js_condition(
                editor.web, f"!document.querySelector({json.dumps(button_selector('undo'))}).disabled"
            )
            run_js(editor.web, _type(ord_, " typed") + _click("undo"))
            wait_for_condition(lambda: sound_filename(note.fields[0]) == source, message="undo")
        else:  # one that takes a while
            run_js(editor.web, _click("denoise") + _type(ord_, " typed"))
            wait_for_condition(lambda: sound_filename(note.fields[0]) != source, message="the edit")

        now = sound_filename(note.fields[0])
        _settle(editor)

        shown = wait_for_js_condition(editor.web, f"[{_editable(0)}.textContent, {_editable(1)}.textContent]")
        saved = anki_mw.col.get_note(note.id).fields
        for fields in (shown, note.fields, saved):
            assert "typed" in fields[ord_], fields
            assert sound_filename(fields[0]) == now, fields
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("view", ["rich text", "HTML"])
def test_typing_on_in_the_audio_field_keeps_the_new_file(anki_mw, view: str) -> None:
    """Anki leaves the text the caret is in as it is when the note changes; the next key would save the old file."""
    media_dir = Path(anki_mw.col.media.dir())
    first, second = f"editor_caret_{view[:4]}_1.wav", f"editor_caret_{view[:4]}_2.wav"
    for name in (first, second):
        generate_tone(media_dir / name, 1.0)
    note = basic_audio_note(anki_mw, first, second)
    editor, parent = open_editor(anki_mw, note)
    cm = "document.querySelector('.field-container[data-index=\"0\"] .CodeMirror')?.CodeMirror"
    try:
        wait_for_single_controls(editor, first)
        wait_for_js_condition(editor.web, f"!!{_editable(0)}")
        if view == "HTML":
            run_js(editor.web, "document.querySelector('.field-container[data-index=\"0\"] .plain-text-badge').click()")
            wait_for_js_condition(editor.web, f"!!{cm}")
            run_js(editor.web, f"{cm}.focus(); {cm}.setCursor({{ line: 0, ch: 3 }})")
            wait_for_js_condition(editor.web, f"{cm}.hasFocus()")
            shown, write = f"{cm}.getValue()", f"{cm}.replaceSelection(' typed')"
        else:
            run_js(editor.web, _type(0, ""))
            shown, write = f"{_editable(0)}.textContent", "document.execCommand('insertText', false, ' typed')"
        _settle(editor)
        made = click_and_wait_for_new_file(editor, note, media_dir, "faster", first)
        text = wait_for_js_condition(editor.web, shown, lambda text: made in text and first not in text)
        assert second in text

        run_js(editor.web, write)  # where the caret was
        _settle(editor)
        for html in (note.fields[0], anki_mw.col.get_note(note.id).fields[0]):
            assert "typed" in html
            assert sound_filename(html) == made
            assert f"[sound:{second}]" in html
            assert view == "rich text" or html.startswith("Pro typedmpt"), html
    finally:
        editor.set_note(None)
        parent.close()
