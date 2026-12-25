"""Text the user is still typing survives an edit: Anki's page saves a field only 600 ms after the last key."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import (
    activate,
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import generate_tone, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.persistent_undo_helpers import reset_persistent_undo_db
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_presets import preset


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
        activate(editor)
        if view == "HTML":
            run_js(editor.web, "document.querySelector('.field-container[data-index=\"0\"] .plain-text-badge').click()")
            # Anki fills it in later, and then puts the caret at the end.
            at_the_end = f"{cm}.getValue() && {cm}.getCursor().ch === {cm}.getValue().length"
            wait_for_js_condition(editor.web, f"{cm}?.hasFocus() && {at_the_end}")
            run_js(editor.web, f"{cm}.focus(); {cm}.setCursor({{ line: 0, ch: 3 }})")
            wait_for_js_condition(editor.web, f"{cm}.hasFocus()")
            shown, write = f"{cm}.getValue()", f"{cm}.replaceSelection(' typed')"
        else:
            run_js(editor.web, _type(0, ""))
            shown, write = f"{_editable(0)}.textContent", "document.execCommand('insertText', false, ' typed')"
        _settle(editor)
        if view == "HTML":
            assert wait_for_js_condition(editor.web, f"{cm}.getCursor().ch") == 3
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


def test_the_undo_of_an_earlier_session_goes_on_while_typing(anki_mw, monkeypatch) -> None:
    reset_persistent_undo_db(anki_mw)
    media_dir = Path(anki_mw.col.media.dir())
    source = "editor_typing_old_undo.wav"
    generate_tone(media_dir / source, 1.0)
    note = basic_audio_note(anki_mw, source)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source)
        click_and_wait_for_new_file(editor, note, media_dir, "faster", source)
    finally:
        editor.set_note(None)
        parent.close()
    editor, parent = open_editor(anki_mw, note)
    undo = f"document.querySelector({json.dumps(button_selector('undo'))})"
    try:
        wait_for_js_condition(editor.web, f"!!{_editable(0)} && {undo}?.disabled === false", timeout=10.0)
        undo_log = import_runtime_addon_module(".runtime").persistent_undo()
        chain = undo_log.chain

        def slow_chain(target, limit, done) -> None:
            chain(target, limit, lambda rows: anki_mw.progress.single_shot(300, lambda: done(rows), False))

        monkeypatch.setattr(undo_log, "chain", slow_chain)
        run_js(editor.web, _click("undo") + _type(0, " typed"))
        wait_for_condition(lambda: sound_filename(note.fields[0]) == source, message="undo")
        _settle(editor)
        assert "typed" in note.fields[0] and sound_filename(note.fields[0]) == source
        wait_for_js_condition(editor.web, "document.querySelector('.sae-controls').dataset.busy !== 'true'")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_presets_graph_is_drawn_while_typing(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = "editor_typing_preset.wav"
    generate_tone(media_dir / source, 1.0)
    note = basic_audio_note(anki_mw, source)
    configure(anki_mw, audio_processing_presets=[preset("Slow graph", ("slower", {"speed_step": 1.25}), graph=True)])
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source)
        wait_for_js_condition(editor.web, f"!!{_editable(1)}")
        run_js(editor.web, _type(1, " typed") + _click("preset"))
        wait_for_condition(lambda: sound_filename(note.fields[0]) != source, message="the preset")
        wait_for_track(editor, lambda state: state["sourceFilename"] == sound_filename(note.fields[0]))
        assert "typed" in note.fields[1]
    finally:
        editor.set_note(None)
        parent.close()
