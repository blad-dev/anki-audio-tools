"""Presets and trigger rules made in the Settings window (F-SET-03, F-SET-04).

Ported from the original's e2e/test_processing_presets.py and e2e/test_trigger_automation.py; the last test is this
version's own.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings
from tests.e2e.editor_helpers import open_editor, wait_for_single_controls
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    run_js,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_processing_presets import preset
from tests.e2e.test_trigger_action_workflows import add_note_in_add_window, converted


def _id(name: str) -> str:
    return f'[data-testid="{name}"]'


def _open_tab(anki_mw, tab: str):
    dialog = open_settings_dialog(anki_mw)
    click_selector(dialog, _id(f"settings-tab-{tab}"), timeout=5.0)
    return dialog


def _set(dialog, name: str, value: str) -> None:
    """As typing or choosing does; a choice by its text."""
    wait_for_selector(dialog, _id(name), timeout=5.0)
    run_js(
        dialog,
        f"""(() => {{
          const node = document.querySelector({json.dumps(_id(name))}), text = {json.dumps(value)};
          node.value = [...(node.options ?? [])].find((option) => option.text === text)?.value ?? text;
          node.dispatchEvent(new Event(node.options ? "change" : "input", {{ bubbles: true }}));
        }})()""",
    )
    shown = f"(() => {{ const n = document.querySelector({json.dumps(_id(name))});"
    shown += " return n && (n.options ? n.options[n.selectedIndex]?.text : n.value); })()"
    wait_for_js_condition(dialog, shown, lambda now: now == value, timeout=5.0)


def _config(anki_mw) -> dict:
    return anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)


def test_settings_dialog_constructs_and_saves_processing_preset(anki_mw) -> None:
    configure(anki_mw, audio_processing_presets=[], denoise_algorithm="standard", dpdfnet_attn_limit_db=12)
    dialog = _open_tab(anki_mw, "presets")
    click_selector(dialog, _id("preset-add"), timeout=5.0)
    _set(dialog, "preset-name", "E2E Clean graph")
    click_selector(dialog, _id("preset-graph-enabled"), timeout=5.0)
    save_settings(dialog)

    [saved] = _config(anki_mw)["audio_processing_presets"]
    assert saved["name"] == "E2E Clean graph"
    [step] = saved["steps"]
    assert step["operation"] == "denoise"
    assert step["parameters"] == {"denoise_algorithm": "standard", "dpdfnet_attn_limit_db": 12}
    assert saved["graph"] == {
        "enabled": True,
        "parameters": {
            "graph_voice_range": "general",
            "graph_recording_condition": "auto",
            "graph_smoothness": "very_smooth",
            "graph_connect_short_dropouts_ms": 240,
            "graph_voice_lock": "balanced",
        },
    }


@pytest.mark.allow_native_playback("stop")
def test_user_created_add_trigger_converts_audio_on_added_card(anki_mw) -> None:
    source = Path(anki_mw.col.media.dir()) / "trigger_ui_convert_source.wav"
    generate_tone(source, 0.5)
    configure(anki_mw, audio_trigger_rules=[], output_format="mp3")
    dialog = _open_tab(anki_mw, "triggers")
    click_selector(dialog, _id("trigger-add"), timeout=5.0)  # once the note types are there
    for name, value in (
        ("trigger-name", "E2E convert on add"),
        ("trigger-event", "Add"),
        ("trigger-note-type", "Basic"),
        ("trigger-source-field", "Front"),
        ("trigger-action-type", "Single operation"),
        ("trigger-operation", "Convert"),
    ):
        _set(dialog, name, value)
    wait_for_js_condition(dialog, f"document.querySelector('{_id('trigger-validation')}') === null", bool, timeout=5.0)
    save_settings(dialog)
    assert [rule["name"] for rule in _config(anki_mw)["audio_trigger_rules"]] == ["E2E convert on add"]

    note_id = add_note_in_add_window(anki_mw, source.name)
    made = converted(anki_mw, note_id, source.name)
    editor, parent = open_editor(anki_mw, anki_mw.col.get_note(note_id))
    try:
        wait_for_single_controls(editor, made)
        wait_for_selector(editor.web, '[data-sae-command="play"]', timeout=10.0)
    finally:
        editor.set_note(None)
        parent.close()


def test_a_preset_that_can_not_run_is_not_saved_and_the_window_stays(anki_mw) -> None:
    saved = [preset("Quicker", ("faster", {"speed_step": 1.25}))]
    configure(anki_mw, audio_processing_presets=saved)
    dialog = _open_tab(anki_mw, "presets")
    try:
        click_selector(dialog, _id("preset-step-0-remove"), timeout=5.0)
        click_selector(dialog, _id("settings-save"), timeout=5.0)
        wait_for_js_condition(
            dialog,
            f"document.querySelector('{_id('save-error')}')?.textContent",
            lambda text: "at least one transform step or Graph output" in str(text),
            timeout=5.0,
        )
        assert dialog.isVisible()
        assert _config(anki_mw)["audio_processing_presets"] == saved
        click_selector(dialog, _id("preset-graph-enabled"), timeout=5.0)
        save_settings(dialog)
    finally:
        if dialog.isVisible():
            dialog.close()
    wait_for_condition(lambda: _config(anki_mw)["audio_processing_presets"] != saved, timeout=5.0, message="not saved")


def test_a_preset_step_is_dragged_to_another_place(anki_mw) -> None:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    configure(anki_mw, audio_processing_presets=[preset("Three", ("slower", {}), ("convert", {}), ("volume_up", {}))])
    dialog = _open_tab(anki_mw, "presets")
    steps = "[...document.querySelectorAll('.sae-preset-step strong')].map((n) => n.textContent.slice(3))"
    before = wait_for_js_condition(dialog, steps, lambda names: len(names) == 3)
    boxes = """(() => [...document.querySelectorAll('.sae-preset-step')].map((step) => {
      const box = step.getBoundingClientRect(), grip = step.querySelector('.sae-grip').getBoundingClientRect();
      return [grip.left + grip.width / 2, grip.top + grip.height / 2, box.top + box.height / 2];
    }))()"""
    places = wait_for_js_condition(dialog, boxes, lambda found: found[2][2] < 900)
    pointer, left = dialog.web.focusProxy(), Qt.MouseButton.LeftButton
    x, y, _middle = places[0]
    QTest.mousePress(pointer, left, pos=QPoint(round(x), round(y)))
    for part in range(1, 11):
        QTest.mouseMove(pointer, QPoint(round(x), round(y + (places[1][2] - places[0][2] + 10) * part / 10)))
        QTest.qWait(20)
    moved = "getComputedStyle(document.querySelectorAll('.sae-preset-step')[1]).transform"
    wait_for_js_condition(dialog, moved, lambda value: value != "none")  # it makes room
    QTest.mouseRelease(pointer, left, pos=QPoint(round(x), round(y + places[1][2] - places[0][2] + 10)))
    wait_for_js_condition(dialog, steps, lambda names: names == [before[1], before[0], before[2]], timeout=5.0)
    save_settings(dialog)
    [saved] = _config(anki_mw)["audio_processing_presets"]
    assert [step["operation"] for step in saved["steps"]] == ["convert", "slower", "volume_up"]
