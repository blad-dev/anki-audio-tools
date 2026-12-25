"""What the Settings window shows and what it may save (F-SET); pure."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from snappy_audio_editor.settings import changes, checked, settings_config

CONFIG = json.loads((Path(__file__).parents[2] / "addon/snappy_audio_editor/config.json").read_text(encoding="utf-8"))
RULE = {
    "id": "r",
    "name": "Convert",
    "enabled": True,
    "event": "add",
    "note_type": {"id": 5, "name": "Basic"},
    "source_field": "Front",
    "action_type": "operation",
    "operation": "convert",
    "preset_id": None,
    "target_field": None,
    "parameters": {"target_format": "mp3"},
}


def shown(**settings: Any) -> dict[str, Any]:
    return copy.deepcopy(dict(settings_config({**CONFIG, **settings})))


def test_the_defaults_are_shown_as_they_are_and_can_be_saved() -> None:
    config = shown()
    assert sorted(config["visible_editor_buttons"]) == sorted(CONFIG["visible_editor_buttons"])
    assert {
        **{key: CONFIG[key] for key in config},
        "visible_editor_buttons": config["visible_editor_buttons"],
    } == config
    assert set(CONFIG) - set(config) == {"_config_version", "share_agreed"}
    assert checked(config) == config


def test_an_empty_or_broken_config_shows_the_defaults() -> None:
    assert settings_config({}) == settings_config({**CONFIG, "audio_processing_presets": []})
    broken = dict.fromkeys(CONFIG, object())
    assert settings_config(broken) == {**settings_config({}), "audio_processing_presets": [], "audio_trigger_rules": []}


@pytest.mark.parametrize(
    ("key", "value", "saved"),
    [
        ("min_speed", 0.05, 0.2),
        ("min_speed", 0.256, 0.26),
        ("editor_history_size", 5, 5),
        ("max_volume_db", 99, 40.0),
        ("chorusing_marker_interval_ms", 1, 50),
        ("editor_history_size", 1000, 100),
        ("batch_files_at_once", 8, 8),
        ("batch_warn_before_replacing", False, False),
        ("recordings_after_note", "trash", "trash"),
        ("recording_reminder", False, False),
        ("recording_reminder_minutes", 0, 1),
        ("recording_stop_minutes", 500, 120),
        ("recording_reminder_again_minutes", 2.5, 2.5),
        ("compare_after_recording", True, True),
        ("batch_files_at_once", 0, 0),
        ("language", "zh_CN", "zh_CN"),
        ("language", "", ""),
        ("repeat_pause_seconds", 1.55, 1.6),
        ("speed_step", 9, 5.0),
        ("share_target", "catbox", "catbox"),
        ("visible_editor_buttons", ["aqe:undo", "aqe:play", "aqe:nonsense"], ["aqe:play", "aqe:undo"]),
    ],
)
def test_a_value_is_brought_into_its_range(key: str, value: object, saved: object) -> None:
    assert checked({**shown(), key: value})[key] == saved


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("min_speed", None),
        ("debug_logging", "yes"),
        ("share_target", "elsewhere"),
        ("editor_history_size", True),
        ("batch_files_at_once", 3),
        ("batch_warn_before_replacing", 0),
        ("recordings_after_note", "burn"),
        ("recordings_after_note", None),
        ("compare_after_recording", 1),
        ("batch_files_at_once", True),
        ("batch_files_at_once", "4"),
        ("language", "fr"),
        ("language", None),
        ("visible_editor_buttons", "aqe:play"),
        ("editor_button_modes", {"aqe:play": "picture"}),
        ("audio_trigger_rules", {}),
    ],
)
def test_a_value_that_is_none_is_refused(key: str, value: object) -> None:
    with pytest.raises(ValueError, match=key):
        checked({**shown(), key: value})


def test_a_missing_or_unknown_setting_is_refused() -> None:
    config = shown()
    del config["min_speed"]
    for raw in (config, {**shown(), "extra": 1}, None, []):
        with pytest.raises(ValueError, match="Invalid settings payload"):
            checked(raw)


def test_presets_and_rules_must_be_complete() -> None:
    preset = CONFIG["audio_processing_presets"][0]
    with pytest.raises(ValueError, match="Preset name must not be empty"):
        checked({**shown(), "audio_processing_presets": [{**preset, "name": " "}]})
    with pytest.raises(ValueError, match="Duplicate preset name"):
        checked(
            {**shown(), "audio_processing_presets": [preset, {**preset, "id": "2", "name": preset["name"].upper()}]}
        )
    for change, problem in (
        ({"name": ""}, "name"),
        ({"operation": "graph"}, "target field"),
        ({"action_type": "preset", "operation": None, "preset_id": "gone"}, "gone"),
        ({"source_field": ""}, "source field"),
        ({"enabled": False, "event": "never"}, "event"),
    ):
        with pytest.raises(ValueError, match=problem):
            checked({**shown(), "audio_trigger_rules": [{**RULE, **change}]})
    with pytest.raises(ValueError, match="Duplicate trigger rule ID"):
        checked({**shown(), "audio_trigger_rules": [RULE, RULE]})
    assert checked({**shown(), "audio_trigger_rules": [RULE]})["audio_trigger_rules"] == [RULE]


def test_a_rule_whose_preset_is_gone_is_shown_and_one_that_is_no_rule_is_not() -> None:
    lost = {**RULE, "action_type": "preset", "operation": None, "preset_id": "gone"}
    sparse = {key: RULE[key] for key in ("id", "event", "note_type", "source_field", "action_type", "operation")}
    config = shown(audio_trigger_rules=[lost, "no rule", {"id": 1}, sparse])
    assert config["audio_trigger_rules"] == [lost, {**RULE, "name": "", "enabled": False, "parameters": {}}]


def test_a_broken_preset_is_left_out() -> None:
    preset = CONFIG["audio_processing_presets"][0]
    assert shown(audio_processing_presets=[{"id": "x"}, preset])["audio_processing_presets"] == [preset]


def test_only_what_the_user_changed_is_saved() -> None:
    before = shown()
    assert changes(before, checked(before)) == {}
    assert changes(before, {**before, "speed_step": 2.0}) == {"speed_step": 2.0}


@pytest.mark.parametrize(
    ("key", "saved", "seen"),
    [
        ("min_speed", 0.5, 0.5),
        ("max_volume_db", -3, -3.0),
        ("editor_history_size", 30, 30),
        ("editor_history_size", "30", 30),
        ("batch_files_at_once", 2, 2),
        ("batch_files_at_once", 3, 0),
        ("recordings_after_note", ["trash"], "ask"),
        ("recording_reminder", "no", True),
        ("recording_reminder_minutes", None, 5),
        ("recording_stop_minutes", "9", 5),
        ("recording_reminder_again_minutes", 20, 20),
        ("compare_after_recording", "yes", False),
        ("language", "de", "de"),
        ("language", ["de"], ""),
    ],
)
def test_a_saved_number_is_shown(key: str, saved: object, seen: object) -> None:
    assert shown(**{key: saved})[key] == seen


def test_the_saved_button_modes_are_shown_and_unknown_ones_left_out() -> None:
    before = shown()["editor_button_modes"]
    assert before["aqe:play"] == "icon"
    saved = {"aqe:play": "text", "aqe:undo": "picture", "aqe:nonsense": "text"}
    assert shown(editor_button_modes=saved)["editor_button_modes"] == {**before, "aqe:play": "text"}


@pytest.mark.parametrize("change", [{"id": 1}, {"note_type": None}, {"event": "open"}, {"action_type": "share"}])
def test_a_rule_the_window_could_not_edit_is_left_out(change: dict[str, Any]) -> None:
    assert shown(audio_trigger_rules=[{**RULE, **change}])["audio_trigger_rules"] == []


def test_a_rule_with_gaps_is_shown_with_empty_texts() -> None:
    rule = {**RULE, "event": "edit", "note_type": {"id": "5"}, "source_field": None}
    (seen,) = shown(audio_trigger_rules=[rule])["audio_trigger_rules"]
    assert seen == {**RULE, "event": "edit", "note_type": {"id": None, "name": ""}, "source_field": ""}


def test_what_the_user_chose_is_shown() -> None:
    chosen = {
        "recordings_after_note": "trash",
        "keyboard_shortcuts": {"play": "Ctrl+Alt+P"},
        "interface_size_percent": 150,
    }
    config = shown(**chosen)
    assert {key: config[key] for key in chosen} == chosen
    assert {key: checked(config)[key] for key in chosen} == chosen


def test_a_size_that_is_none_of_the_choices_is_not_saved() -> None:
    with pytest.raises(ValueError, match="interface_size_percent"):
        checked({**shown(), "interface_size_percent": 205})


@pytest.mark.parametrize(
    ("low", "high", "said"),
    [("min_speed", "max_speed", "speed"), ("min_volume_db", "max_volume_db", "volume")],
)
def test_a_minimum_above_its_maximum_is_not_saved(low: str, high: str, said: str) -> None:
    config = dict(settings_config({}))
    config[low], config[high] = 3.0, 2.0
    with pytest.raises(ValueError, match=rf"^The minimum {said} must not be above the maximum {said}\.$"):
        checked(config)
    config[low] = 2.0
    assert checked(config)[low] == 2.0
