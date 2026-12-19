"""Persistent history across editor sessions: menu labels, depth jumps, undone rows (F-HIS-02).

Ported from the original's e2e/test_editor_persistent_history_workflow.py. v2 writes the journal on a
worker thread, so the test waits for the rows where the original read them at once.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.persistent_undo_helpers import persistent_history_rows
from tests.e2e.test_editor_undo_redo_workflow import (
    history_item_selector,
    history_labels_js,
    history_menu_selector,
    wait_for_status,
)


def test_processing_persistent_history_survives_editor_reopen(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_persistent_history_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    rows_before = len(persistent_history_rows(anki_mw))

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        first_generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_status(editor, "Increased speed to x1.5.")
        second_generated = click_and_wait_for_new_file(editor, note, media_dir, "volume-up", first_generated)
        wait_for_status(editor, "Increased volume by 15 dB.")
        third_generated = click_and_wait_for_new_file(editor, note, media_dir, "slower", second_generated)
        wait_for_status(editor, "Decreased speed to x1.5.")
        wait_for_condition(
            lambda: len(persistent_history_rows(anki_mw)) >= rows_before + 3,
            timeout=5.0,
            message="The edits were not recorded in the persistent history",
        )
        rows_after_render = persistent_history_rows(anki_mw)
        assert [row["status_summary"] for row in rows_after_render[-3:]] == [
            "Increased speed to x1.5.",
            "Increased volume by 15 dB.",
            "Decreased speed to x1.5.",
        ]
        assert [row["undone_at_ms"] for row in rows_after_render[-3:]] == [None, None, None]
    finally:
        editor.set_note(None)
        parent.close()

    reopened, reopened_parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(reopened, third_generated)
        click_selector(reopened.web, history_menu_selector("undo"), timeout=5.0)
        wait_for_selector(reopened.web, history_item_selector("undo", 3), timeout=5.0)
        undo_labels = wait_for_js_condition(
            reopened.web, history_labels_js("undo"), lambda labels: len(labels) >= 3, timeout=5.0
        )
        assert undo_labels[:3] == [
            "Decreased speed to x1.5.",
            "Increased volume by 15 dB.",
            "Increased speed to x1.5.",
        ]
        click_selector(reopened.web, history_item_selector("undo", 2), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == first_generated,
            timeout=5.0,
            message="Persistent undo history jump did not restore the selected generated reference",
        )
        wait_for_condition(
            lambda: (
                [row["undone_at_ms"] is not None for row in persistent_history_rows(anki_mw)[-3:]]
                == [False, True, True]
            ),
            timeout=5.0,
            message="The restored rows were not marked undone",
        )
    finally:
        reopened.set_note(None)
        reopened_parent.close()

    reopened_again, reopened_again_parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(reopened_again, first_generated)
        click_selector(reopened_again.web, history_menu_selector("undo"), timeout=5.0)
        wait_for_selector(reopened_again.web, history_item_selector("undo", 1), timeout=5.0)
        remaining_labels = wait_for_js_condition(
            reopened_again.web, history_labels_js("undo"), lambda labels: len(labels) >= 1, timeout=5.0
        )
        assert remaining_labels[:1] == ["Increased speed to x1.5."]
        assert third_generated not in note.fields[0]
    finally:
        reopened_again.set_note(None)
        reopened_again_parent.close()
