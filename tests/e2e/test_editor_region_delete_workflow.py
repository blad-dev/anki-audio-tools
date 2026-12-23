"""Delete Region and Delete the rest cut the graph's selection out of the clip, or everything else (F-OPS-21).

Ported from the original's e2e/test_editor_region_delete_workflow.py and test_editor_region_resize_workflow.py, on a
real recording instead of a tone.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.conftest import ffmpeg_tool
from tests.e2e.cursor_helpers import drag_handle, is_range, open_real_graph_editor, real_clip, real_mp3, shift_drag
from tests.e2e.editor_helpers import (
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    wait_for_generated_file,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import (
    click_selector,
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js_condition,
)
from tests.media_oracles import probe_audio


def _duration_ms(path: Path) -> float:
    return probe_audio(ffmpeg_tool("ffprobe"), path).duration_s * 1000


def _select(editor, start: float, end: float) -> dict[str, float]:
    """Select from ``start`` to ``end`` (ratios of the clip); the selection in ms."""
    shift_drag(editor, start, end)
    state = wait_for_track(
        editor, lambda s: is_range(s["selection"], start * s["durationMs"], end * s["durationMs"], tolerance=10)
    )
    return {key: round(value) for key, value in state["selection"].items()}


def _wait_for_redraw(editor, name: str) -> dict:
    """The graph follows the edit: the new file, all of it selected, with the cursor at its start."""
    return wait_for_track(
        editor,
        lambda s: s["sourceFilename"] == name and is_range(s["selection"], 0, s["durationMs"]) and s["anchorMs"] == 0,
    )


BOTH_FORMATS = pytest.mark.parametrize("make", [real_mp3, real_clip], ids=["mp3", "ogg"])


@BOTH_FORMATS
def test_delete_region_button_cuts_middle_region_and_redraws_graph(anki_mw, make) -> None:
    _edit_the_middle(anki_mw, make, keep=False)


@BOTH_FORMATS
def test_delete_rest_button_keeps_selected_middle_region_and_redraws_graph(anki_mw, make) -> None:
    _edit_the_middle(anki_mw, make, keep=True)


def _edit_the_middle(anki_mw, make, *, keep: bool) -> None:
    source = make(anki_mw)
    original_bytes, original_ms = source.read_bytes(), _duration_ms(source)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    note = editor.note
    try:
        selected = _select(editor, 0.25, 0.625)
        start, end = selected["startMs"], selected["endMs"]
        command = "delete-rest" if keep else "delete-selection"
        trusted_pointer_to_selector(editor.web, button_selector(command), click=True)
        name = wait_for_generated_file(note, source.parent, source.name)
        _wait_for_redraw(editor, name)
        summary = f"{'Kept only' if keep else 'Deleted'} selection {start}-{end} ms."
        wait_for_js_condition(editor.web, status_js(), lambda text: text == summary, timeout=5.0)

        expected = end - start if keep else original_ms - (end - start)
        assert _duration_ms(source.parent / name) == pytest.approx(expected, abs=60)  # an MP3 frame or two of padding
        assert Path(name).suffix == source.suffix
        assert name.lower().startswith(f"{source.stem.lower()}__aqe_")  # Anki may lower-case it
        assert source.read_bytes() == original_bytes
    finally:
        editor.set_note(None)
        parent.close()

    reopened, reopened_parent = open_editor(anki_mw, note)
    try:
        click_selector(reopened.web, button_selector("undo"), timeout=10.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == source.name,
            timeout=5.0,
            message="Undo in a reopened editor did not bring the original clip back",
        )
    finally:
        reopened.set_note(None)
        reopened_parent.close()


def test_delete_region_after_resize_uses_resized_range(anki_mw) -> None:
    source = real_mp3(anki_mw)
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        _select(editor, 0.25, 0.5)
        drag_handle(editor, "end", 0.5, 0.75)
        duration = track["durationMs"]
        wait_for_track(editor, lambda s: is_range(s["selection"], 0.25 * duration, 0.75 * duration, tolerance=10))
        click_selector(editor.web, button_selector("delete-selection"), timeout=5.0)
        name = wait_for_generated_file(editor.note, source.parent, source.name)
        assert _duration_ms(source.parent / name) == pytest.approx(duration / 2, abs=70)
    finally:
        editor.set_note(None)
        parent.close()


def test_backspace_with_the_graph_focused_deletes_the_region_and_leaves_the_field_text_alone(anki_mw) -> None:
    source = real_mp3(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    try:
        selected = _select(editor, 0.25, 0.5)
        run_js(
            editor.web,
            "document.activeElement.dispatchEvent("
            "new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true, cancelable: true }))",
        )
        name = wait_for_generated_file(editor.note, source.parent, source.name)
        summary = f"Deleted selection {selected['startMs']}-{selected['endMs']} ms."
        wait_for_js_condition(editor.web, status_js(), lambda text: text == summary, timeout=5.0)
        assert editor.note.fields[0].count("[sound:") == 1
        assert sound_filename(editor.note.fields[0]) == name
    finally:
        editor.set_note(None)
        parent.close()


def test_a_region_of_a_file_the_field_no_longer_has_is_refused(anki_mw) -> None:
    """The page and Python can disagree for a moment; Python checks the file the selection was made on."""
    source = real_mp3(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    try:
        run_js(
            editor.web,
            "pycmd('snappy:' + JSON.stringify({cmd: 'region', note: __snappy.note, ord: 0, file: 0,"
            " source: 'other.mp3', start_ms: 0, end_ms: 500, keep: false}))",
        )
        wait_for_js_condition(
            editor.web,
            status_js(),
            lambda text: text == "AQE-GRAPH-001: The selected graph no longer matches the current audio.",
            timeout=5.0,
        )
        assert sound_filename(editor.note.fields[0]) == source.name
    finally:
        editor.set_note(None)
        parent.close()


def test_closing_the_editor_while_the_graph_follows_an_edit_keeps_the_add_on_working(anki_mw) -> None:
    """After an edit the page asks for the new file's graph by itself. When the editor closes at that moment, the
    command and its result find no note and no page. Anki removes a hook that raises, which made every button of the
    add-on dead until Anki restarted."""
    source = real_mp3(anki_mw)
    for _ in range(3):
        editor, parent, _track = open_real_graph_editor(anki_mw, source)
        try:
            _select(editor, 0.25, 0.5)
            click_selector(editor.web, button_selector("delete-selection"), timeout=5.0)
            wait_for_generated_file(editor.note, source.parent, source.name)
        finally:
            editor.set_note(None)
            parent.close()


@BOTH_FORMATS
def test_copy_region_puts_the_selection_beside_the_clip_as_a_second_file(anki_mw, make) -> None:
    """A word cut out for learning, with its sentence left as it is (SPEC C14)."""
    source = make(anki_mw)
    original_bytes = source.read_bytes()
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    note = editor.note

    def names() -> list[str]:
        return re.findall(r"\[sound:([^\]]+)\]", note.fields[0])

    def copy(start: float, end: float, count: int) -> dict[str, float]:
        selected = _select(editor, start, end)
        trusted_pointer_to_selector(editor.web, button_selector("copy-selection"), click=True)
        summary = f"Copied selection {selected['startMs']}-{selected['endMs']} ms into a new file."
        wait_for_js_condition(editor.web, status_js(), lambda text: text == summary, timeout=10.0)
        wait_for_condition(lambda: len(names()) == count, timeout=5.0, message=f"No {count} files: {note.fields[0]}")
        return selected

    try:
        before = note.fields[0]
        selected = copy(0.25, 0.5, 2)
        assert note.fields[0].startswith(before)
        assert names()[0] == source.name
        word = source.parent / names()[1]
        assert word.suffix == source.suffix
        assert _duration_ms(word) == pytest.approx(selected["endMs"] - selected["startMs"], abs=60)
        # The toolbar, the graph and the selection stay with the sentence; the picker knows the word.
        state = wait_for_track(editor, lambda s: s["sourceFilename"] == source.name)
        assert is_range(state["selection"], selected["startMs"], selected["endMs"], tolerance=2)
        shown = wait_for_js_condition(editor.web, "document.querySelector('[data-sae-split=file]')?.textContent", bool)
        assert "1/2" in shown

        copy(0.5, 0.75, 3)
        assert names()[:2] == [source.name, word.name]  # the second word comes after the first

        # The sentence can still be edited and brought back, the words stay.
        words = names()[1:]
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        wait_for_condition(lambda: names()[0] != source.name, timeout=10.0, message="Faster changed nothing")
        click_selector(editor.web, button_selector("undo"), timeout=10.0)
        wait_for_condition(lambda: names() == [source.name, *words], timeout=5.0, message=note.fields[0])
        assert source.read_bytes() == original_bytes
    finally:
        editor.set_note(None)
        parent.close()
