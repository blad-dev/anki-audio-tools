"""Editor undo/redo and history split buttons (F-HIS-01, F-TB-19).

Ported from the original's e2e/test_editor_undo_redo_workflow.py. Where the
original waited for the graph to show a file, these tests check the toolbar's source file.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    sound_filename,
    wait_for_single_controls,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)

STATUS = "document.querySelector('.sae-controls[data-sae-ord=\"0\"] .sae-status').textContent"


def history_menu_selector(direction: str, ord_: int = 0) -> str:
    return f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-menu="{direction}"]'


def history_item_selector(direction: str, steps: int, ord_: int = 0) -> str:
    return f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-history="{direction}"][data-sae-steps="{steps}"]'


def history_labels_js(direction: str, ord_: int = 0) -> str:
    selector = json.dumps(f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-history="{direction}"]')
    return f"Array.from(document.querySelectorAll({selector})).map((node) => node.textContent)"


def wait_for_status(editor, text: str) -> None:
    wait_for_js_condition(editor.web, STATUS, lambda value: value == text, timeout=10.0)


def wait_for_controls_source(editor, filename: str) -> None:
    wait_for_js_condition(
        editor.web,
        "document.querySelector('.sae-controls[data-sae-ord=\"0\"]')?.dataset.saeSource",
        lambda value: value == filename,
        timeout=10.0,
    )


def test_undo_restores_previous_generated_reference(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_undo_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        previous_name = source.name
        generated_names: list[str] = []
        for command in ("faster", "volume-up", "slower", "volume-down"):
            previous_name = click_and_wait_for_new_file(editor, note, media_dir, command, previous_name)
            generated_names.append(previous_name)
            wait_for_controls_source(editor, previous_name)

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == generated_names[-2],
            timeout=5.0,
            message="Undo did not restore the previous generated audio reference",
        )
        wait_for_controls_source(editor, generated_names[-2])

        assert len(generated_names) == len(set(generated_names))
        assert all((media_dir / name).is_file() for name in generated_names)
    finally:
        editor.set_note(None)
        parent.close()


def test_processing_undo_redo_and_new_edit_clears_redo(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_redo_stack_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        first_generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_status(editor, "Increased speed to x1.5.")
        wait_for_controls_source(editor, first_generated)
        second_generated = click_and_wait_for_new_file(editor, note, media_dir, "volume-up", first_generated)
        wait_for_status(editor, "Increased volume by 15 dB.")
        wait_for_controls_source(editor, second_generated)

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == first_generated,
            timeout=5.0,
            message="Undo did not restore the previous generated reference",
        )
        click_selector(editor.web, button_selector("redo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == second_generated,
            timeout=5.0,
            message="Redo did not restore the undone generated reference",
        )
        wait_for_status(editor, "Redid: Increased volume by 15 dB.")

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == first_generated,
            timeout=5.0,
            message="Second undo did not restore the previous generated reference",
        )
        wait_for_status(editor, "Undid: Increased speed to x1.5.")
        wait_for_controls_source(editor, first_generated)
        click_selector(editor.web, button_selector("volume-up"), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) not in {first_generated, second_generated},
            timeout=30.0,
            message="The new edit did not replace the restored reference",
        )
        third_generated = sound_filename(note.fields[0])
        wait_for_status(editor, "Increased volume by 15 dB.")
        wait_for_js_condition(
            editor.web,
            f"""
            (() => {{
              const controls = document.querySelector('.sae-controls[data-sae-ord="0"]');
              const redo = document.querySelector({json.dumps(button_selector("redo"))});
              return controls?.dataset.saeSource === {json.dumps(third_generated)}
                && redo !== null
                && redo.disabled === true;
            }})()
            """,
            lambda value: value is True,
            timeout=5.0,
        )
        assert (media_dir / third_generated).is_file()
        assert sound_filename(note.fields[0]) == third_generated
    finally:
        editor.set_note(None)
        parent.close()


def test_processing_history_split_buttons_jump_multiple_steps(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_history_split_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        first_generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_status(editor, "Increased speed to x1.5.")
        second_generated = click_and_wait_for_new_file(editor, note, media_dir, "volume-up", first_generated)
        wait_for_status(editor, "Increased volume by 15 dB.")
        third_generated = click_and_wait_for_new_file(editor, note, media_dir, "slower", second_generated)
        wait_for_status(editor, "Decreased speed to x1.5.")

        click_selector(editor.web, history_menu_selector("undo"), timeout=5.0)
        wait_for_selector(editor.web, history_item_selector("undo", 2), timeout=5.0)
        undo_labels = wait_for_js_condition(
            editor.web, history_labels_js("undo"), lambda labels: len(labels) >= 2, timeout=5.0
        )
        assert undo_labels[:2] == ["Increased volume by 15 dB.", "Increased speed to x1.5."]
        click_selector(editor.web, history_item_selector("undo", 2), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == first_generated,
            timeout=5.0,
            message="Undo history jump did not restore the selected generated reference",
        )

        click_selector(editor.web, history_menu_selector("redo"), timeout=5.0)
        wait_for_selector(editor.web, history_item_selector("redo", 2), timeout=5.0)
        click_selector(editor.web, history_item_selector("redo", 2), timeout=5.0)
        wait_for_condition(
            lambda: sound_filename(note.fields[0]) == third_generated,
            timeout=5.0,
            message="Redo history jump did not restore the latest generated reference",
        )
        wait_for_js_condition(
            editor.web,
            f"""
            (() => ({{
              busy: document.querySelector({json.dumps(button_selector("faster"))})?.disabled !== false,
              sourceFilename: document.querySelector('.sae-controls[data-sae-ord="0"]')?.dataset.saeSource || "",
            }}))()
            """,
            lambda value: value["busy"] is False and value["sourceFilename"] == third_generated,
            timeout=10.0,
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_history_resets_when_the_field_gets_other_audio_outside_the_toolbar(anki_mw) -> None:
    # F-HIS-01: the next edit starts from the field's new file, with a fresh state and history.
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_reset_source.wav"
    other = media_dir / "editor_reset_other.wav"
    generate_tone(source, 2.0)
    generate_tone(other, 1.0)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
        wait_for_status(editor, "Increased speed to x1.5.")

        editor.note.fields[0] = f"Typed [sound:{other.name}]"  # as Anki stores what the user typed
        generated = click_and_wait_for_new_file(editor, note, media_dir, "faster", other.name)
        wait_for_status(editor, "Increased speed to x1.5.")
        assert generated.startswith("editor_reset_other__aqe_")
        assert note.fields[0] == f"Typed [sound:{generated}]"

        click_selector(editor.web, button_selector("undo"), timeout=5.0)
        wait_for_status(editor, "Undid: Original audio.")
        assert note.fields[0] == f"Typed [sound:{other.name}]"
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({json.dumps(button_selector('undo'))}).disabled",
            lambda value: value is True,
            timeout=5.0,
        )
    finally:
        editor.set_note(None)
        parent.close()
