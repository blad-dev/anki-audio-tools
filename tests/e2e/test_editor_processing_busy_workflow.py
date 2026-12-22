"""One operation at a time: the busy lock (F-OPS-22, F-STA-02).

Ported from the original's e2e/test_editor_processing_busy_workflow.py. The original locks with a
graph render and also checks the recording buttons; M1 has neither, so
test_processing_command_locks_playback_recording_history_graph_and_modification_controls locks with an
edit and checks the controls M1 has. It is ticked when M2 (graph) and M4 (recording) add their parts.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    editor_token,
    open_editor,
    sound_filename,
    status_js,
    three_audio_field_note,
    wait_for_generated_file,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure
from tests.e2e.race_helpers import HeldReplies

BUTTONS = ("aqe:play", "aqe:analyze", "aqe:faster", "aqe:volume-up", "aqe:undo")


def _pycmd(editor, command: dict[str, object]) -> None:
    command = {"note": editor_token(editor), **command}
    run_js(editor.web, f"globalThis.pycmd({json.dumps('snappy:' + json.dumps(command))})")


def test_fast_clicks_are_ignored_while_processing(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_fast_click_source.wav"
    generate_tone(source, 3.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        selector = button_selector("faster")
        wait_for_selector(editor.web, selector, timeout=10.0)
        run_js(
            editor.web,
            f"""
            const button = document.querySelector({json.dumps(selector)});
            for (let i = 0; i < 5; i++) button.click();
            """,
        )
        generated_name = wait_for_generated_file(note, media_dir, source.name)

        assert list(media_dir.glob("editor_fast_click_source__aqe_*")) == [media_dir / generated_name]
    finally:
        editor.set_note(None)
        parent.close()


def test_three_audio_fields_fast_cross_clicks_lock_globally_and_do_not_corrupt_fields(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = (
        media_dir / "editor_three_fields_one.wav",
        media_dir / "editor_three_fields_two.wav",
        media_dir / "editor_three_fields_three.wav",
    )
    for source in sources:
        generate_tone(source, 3.0)
    note = three_audio_field_note(anki_mw, tuple(source.name for source in sources))

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster", 0), timeout=10.0)
        wait_for_selector(editor.web, button_selector("faster", 1), timeout=10.0)
        wait_for_selector(editor.web, button_selector("volume-up", 2), timeout=10.0)
        locked = wait_for_js_condition(
            editor.web,
            f"""
            (() => {{
              const button = (ord, command) => document.querySelector(
                `.sae-controls[data-sae-ord="${{ord}}"] [data-sae-command="${{command}}"]`);
              button(0, "faster").click();
              const lockedAfterFirst = Array.from(document.querySelectorAll('.sae-controls button:not(.sae-help)'))
                .every((node) => node.disabled);
              const buttonStyle = getComputedStyle(button(0, "faster"));
              const controlsStyle = getComputedStyle(document.querySelector('.sae-controls[data-sae-ord="0"]'));
              button(1, "faster").click();
              button(2, "volume-up").click();
              // Python refuses too: a command sent past the page's lock changes nothing.
              globalThis.pycmd({json.dumps("snappy:")} + JSON.stringify(
                {{cmd: "edit", note: {json.dumps(editor_token(editor))}, ord: 1, op: "slower"}}));
              return {{
                lockedAfterFirst,
                cursor: buttonStyle.cursor,
                opacity: Number(buttonStyle.opacity),
                borderStyle: controlsStyle.borderTopStyle,
              }};
            }})()
            """,
            lambda value: value is not None and value["lockedAfterFirst"] is True,
            timeout=5.0,
        )
        generated_name = wait_for_generated_file(note, media_dir, sources[0].name, field_index=0)
        unlocked = wait_for_js_condition(
            editor.web,
            """
            Array.from(document.querySelectorAll('.sae-controls [data-sae-command]'))
              .filter((node) => !/^(undo|redo|chorusing-)/.test(node.dataset.saeCommand))
              .every((node) => node.disabled === false)
            """,
            lambda value: value is True,
            timeout=5.0,
        )

        assert locked["lockedAfterFirst"] is True
        assert locked["cursor"] == "not-allowed"
        assert locked["opacity"] < 0.7
        assert locked["borderStyle"] == "dashed"
        assert unlocked is True
        assert sound_filename(note.fields[0]) == generated_name
        assert sound_filename(note.fields[1]) == sources[1].name
        assert sound_filename(note.fields[2]) == sources[2].name
        assert list(media_dir.glob("editor_three_fields_one__aqe_*")) == [media_dir / generated_name]
        assert list(media_dir.glob("editor_three_fields_two__aqe_*")) == []
        assert list(media_dir.glob("editor_three_fields_three__aqe_*")) == []
    finally:
        editor.set_note(None)
        parent.close()


def test_processing_command_locks_playback_recording_history_graph_and_modification_controls(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    sources = (
        media_dir / "editor_busy_controls_one.wav",
        media_dir / "editor_busy_controls_two.wav",
        media_dir / "editor_busy_controls_three.wav",
    )
    for source in sources:
        generate_tone(source, 2.0)
    note = three_audio_field_note(anki_mw, tuple(source.name for source in sources))
    configure(anki_mw, visible_editor_buttons=[*BUTTONS, "aqe:record-voice"])

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster", 0), timeout=10.0)
        for ord_ in (0, 1):
            click_graph_and_wait(editor, lambda state: state["hasTrack"], ord_)
        # The original seeds field 0's history; here one real edit gives it an undo step.
        first = click_and_wait_for_new_file(editor, note, media_dir, "faster", sources[0].name)
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({json.dumps(button_selector('undo', 0))})?.disabled === false",
            lambda value: value is True,
            timeout=5.0,
        )

        state_js = """(() => {
              const button = (ord, command) => document.querySelector(
                `.sae-controls[data-sae-ord="${ord}"] [data-sae-command="${command}"]`);
              return {
                field0Playback: button(0, "play")?.disabled,
                field1Playback: button(1, "play")?.disabled,
                field1Recording: button(1, "record-voice")?.disabled,
                field1Graph: button(1, "graph")?.disabled,
                field0History: button(0, "undo")?.disabled,
                field2Modification: button(2, "volume-up")?.disabled,
              };
            })()
        """
        locked = wait_for_js_condition(
            editor.web,
            f"(() => {{ document.querySelector({json.dumps(button_selector('volume-up', 0))}).click();"
            f" return {state_js}; }})()",
            lambda state: state is not None,
            timeout=5.0,
        )
        wait_for_generated_file(note, media_dir, first, field_index=0)
        unlocked = wait_for_js_condition(
            editor.web,
            state_js,
            lambda state: state is not None and not any(state.values()),
            timeout=5.0,
        )

        assert locked == {
            "field0Playback": True,
            "field1Playback": True,
            "field1Recording": True,
            "field1Graph": True,
            "field0History": True,
            "field2Modification": True,
        }
        assert unlocked == dict.fromkeys(locked, False)
        assert sound_filename(note.fields[1]) == sources[1].name
        assert sound_filename(note.fields[2]) == sources[2].name
    finally:
        editor.set_note(None)
        parent.close()


def test_still_processing_status_is_replaced_after_mid_render_undo_request(anki_mw, monkeypatch) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_still_processing_volume_undo.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    held = HeldReplies(monkeypatch)
    try:
        wait_for_selector(editor.web, button_selector("volume-up"), timeout=10.0)
        click_selector(editor.web, button_selector("volume-up"), timeout=5.0)
        held.wait_arrived()
        wait_for_js_condition(
            editor.web,
            f"document.querySelector({json.dumps(button_selector('undo'))})?.disabled === true",
            lambda value: value is True,
            timeout=5.0,
        )

        _pycmd(editor, {"cmd": "history", "ord": 0, "file": 0, "direction": "undo", "steps": 1})
        wait_for_js_condition(
            editor.web, status_js(), lambda text: text == "Still processing. Please wait.", timeout=5.0
        )
        held.allow_completion()
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Increased volume by 15 dB.", timeout=10.0)

        assert held.completed.is_set()
        assert sound_filename(note.fields[0]) != source.name
    finally:
        held.allow_completion()
        editor.set_note(None)
        parent.close()
