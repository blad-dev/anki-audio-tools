"""Speed and Volume split buttons: the field's own value, and promoting it to the default (F-SPL-01..04).

Ported from the original's e2e/test_editor_processing_split_buttons_workflow.py; its `aqe-split-*` test ids
are `sae-split-*` here.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.editor_helpers import (
    basic_audio_note,
    click_and_wait_for_new_file,
    open_editor,
    status_js,
    wait_for_single_controls,
)
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure


def split_slug(command: str) -> str:
    groups = {"volume-up": "volume", "volume-down": "volume", "faster": "speed", "slower": "speed"}
    return groups.get(command, command)


def split_menu_selector(command: str, ord_: int = 0) -> str:
    return f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-menu="{split_slug(command)}"]'


def split_part(command: str, name: str, ord_: int = 0) -> str:
    return f'[data-testid="sae-split-{ord_}-{split_slug(command)}-{name}"]'


def split_value_state_js(command: str, ord_: int = 0) -> str:
    return f"""
    (() => {{
      const input = document.querySelector({json.dumps(split_part(command, "value", ord_))});
      const slider = document.querySelector({json.dumps(split_part(command, "slider", ord_))});
      return input && slider ? {{
        inputMax: input.max, inputMin: input.min, inputStep: input.step,
        inputValue: input.value, sliderValue: slider.value,
      }} : "missing";
    }})()
    """


def set_split_input(editor, command: str, name: str, value: str, ord_: int = 0) -> None:
    """Set the popover's number field or slider as typing or dragging does: the value, then an input event.
    Waits for it first: the popover comes with the lazy bundle, which may still be loading after the click."""
    selector = json.dumps(split_part(command, name, ord_))
    wait_for_js_condition(editor.web, f"!!document.querySelector({selector})", bool, timeout=5.0)
    run_js(
        editor.web,
        f"""
        (() => {{
          const node = document.querySelector({json.dumps(split_part(command, name, ord_))});
          node.value = {json.dumps(value)};
          node.dispatchEvent(new Event("input", {{ bubbles: true }}));
        }})()
        """,
    )


def wait_for_status(editor, text: str, ord_: int = 0) -> None:
    wait_for_js_condition(editor.web, status_js(ord_), lambda value: value == text, timeout=30.0)


def test_volume_split_button_uses_settings_default_and_local_value(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_split_volume_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, volume_step_db=6)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("volume-up"), timeout=5.0)
        state = wait_for_js_condition(
            editor.web,
            split_value_state_js("volume-up"),
            lambda value: isinstance(value, dict) and value["inputValue"] == "6",
            timeout=5.0,
        )
        assert (state["inputMin"], state["inputMax"], state["inputStep"]) == ("1", "40", "0.5")
        # The popover overlaps the next field's sticky label; it must paint above it, as the original's did.
        covered = wait_for_js(
            editor.web,
            """(() => { const pop = document.querySelector('.sae-popover'), r = pop.getBoundingClientRect();
              return [[0.1, 0.1], [0.9, 0.1], [0.5, 0.5], [0.1, 0.9], [0.9, 0.9]]
                .map(([x, y]) => document.elementFromPoint(r.left + r.width * x, r.top + r.height * y))
                .filter((node) => !pop.contains(node)).map((node) => node && node.className); })()""",
        )
        assert covered == []

        set_split_input(editor, "volume-up", "value", "6.5")
        generated = click_and_wait_for_new_file(editor, note, media_dir, "volume-up", source.name)
        wait_for_status(editor, "Increased volume by 6.5 dB.")
        assert (media_dir / generated).is_file()
        assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["volume_step_db"] == 6
    finally:
        editor.set_note(None)
        parent.close()


def test_split_tooltip_save_icon_promotes_local_volume_value_to_settings(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_split_save_default_source.wav"
    generate_tone(source, 2.0)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, volume_step_db=3)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, split_menu_selector("volume-up"), timeout=5.0)
        set_split_input(editor, "volume-up", "slider", "6")
        click_selector(editor.web, split_part("volume-up", "save-default"), timeout=5.0)

        wait_for_condition(
            lambda: anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["volume_step_db"] == 6,
            timeout=5.0,
            message="Split default save did not update volume_step_db",
        )
        wait_for_status(editor, "Saved quick settings as defaults.")
    finally:
        editor.set_note(None)
        parent.close()
