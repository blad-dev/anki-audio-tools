"""The configurable toolbar and the speed/volume quick settings (F-TB-01..03, F-TB-16, F-TB-17, F-SPL-01..04)."""

from __future__ import annotations

import math

import pytest
from snappy_audio_editor.operations import EditConfig, EditState, clamp_step, operation_summary
from snappy_audio_editor.toolbar import (
    DEFAULT_EDITOR_BUTTON_MODES,
    DEFAULT_VISIBLE_EDITOR_BUTTONS,
    quick_settings,
    quick_value,
    toolbar_buttons,
)


def test_defaults_are_the_originals_17_visible_commands_and_per_command_modes() -> None:
    assert len(DEFAULT_VISIBLE_EDITOR_BUTTONS) == 17
    assert "aqe:volume-up" not in DEFAULT_VISIBLE_EDITOR_BUTTONS
    assert DEFAULT_EDITOR_BUTTON_MODES["aqe:slower"] == "icon"
    assert DEFAULT_EDITOR_BUTTON_MODES["aqe:preset"] == "text"
    assert len(DEFAULT_EDITOR_BUTTON_MODES) == 25


def test_the_default_toolbar_shows_the_built_commands_as_icons_and_hides_volume() -> None:
    assert toolbar_buttons({}) == [
        {"command": "play", "mode": "icon"},
        {"command": "show-file", "mode": "icon"},
        {"command": "share", "mode": "icon"},
        {"command": "slower", "mode": "icon"},
        {"command": "faster", "mode": "icon"},
        {"command": "reduce-size", "mode": "text"},
        {"command": "undo", "mode": "icon"},
        {"command": "redo", "mode": "icon"},
    ]


def test_buttons_keep_the_toolbar_order_whatever_the_order_of_the_visible_list() -> None:
    config = {
        "visible_editor_buttons": ["aqe:redo", "aqe:volume-up", "aqe:convert", "aqe:play", "aqe:volume-down"],
        "editor_button_modes": {"aqe:play": "text", "aqe:volume-up": "text"},
    }
    assert toolbar_buttons(config) == [
        {"command": "play", "mode": "text"},
        {"command": "volume-down", "mode": "icon"},
        {"command": "volume-up", "mode": "text"},
        {"command": "convert", "mode": "text"},
        {"command": "redo", "mode": "icon"},
    ]


def test_an_empty_list_hides_every_button() -> None:
    assert toolbar_buttons({"visible_editor_buttons": []}) == []


@pytest.mark.parametrize("visible", [None, "aqe:play", 3, {"aqe:play": True}])
def test_a_visible_list_that_is_not_a_list_means_the_defaults(visible: object) -> None:
    assert toolbar_buttons({"visible_editor_buttons": visible}) == toolbar_buttons({})


def test_unknown_commands_and_modes_are_ignored() -> None:
    config = {
        "visible_editor_buttons": ["aqe:play", "aqe:nope", 7, None, "play", {"aqe:redo": 1}, ["aqe:undo"]],
        "editor_button_modes": {"aqe:play": "huge"},
    }
    assert toolbar_buttons(config) == [{"command": "play", "mode": "icon"}]
    assert toolbar_buttons({"visible_editor_buttons": ["aqe:play"], "editor_button_modes": "text"}) == [
        {"command": "play", "mode": "icon"}
    ]


def test_quick_settings_start_from_the_config_steps() -> None:
    assert quick_settings({}) == {
        "speed_step": 1.5,
        "volume_step_db": 15.0,
        "output_format": "source",
        "share_target": "litterbox",
        "size_reduction_mode": "normal",
        "size_reduction_bitrate_kbps": 64,
        "size_reduction_sample_rate_hz": 32000,
        "size_reduction_channels": 1,
    }
    config = {"speed_step": 2, "volume_step_db": 6.5, "output_format": "flac", "share_target": "catbox"}
    assert quick_settings(config) == {
        "speed_step": 2.0,
        "volume_step_db": 6.5,
        "output_format": "flac",
        "share_target": "catbox",
        "size_reduction_mode": "normal",
        "size_reduction_bitrate_kbps": 64,
        "size_reduction_sample_rate_hz": 32000,
        "size_reduction_channels": 1,
    }


def test_compress_caps_without_a_saved_value_follow_the_saved_level() -> None:
    gentle = quick_settings({"size_reduction_mode": "gentle"})
    assert (gentle["size_reduction_bitrate_kbps"], gentle["size_reduction_sample_rate_hz"]) == (96, 44100)
    assert gentle["size_reduction_channels"] == 2
    custom = quick_settings({"size_reduction_mode": "aggressive", "size_reduction_bitrate_kbps": 32})
    assert (custom["size_reduction_bitrate_kbps"], custom["size_reduction_sample_rate_hz"]) == (32, 22050)


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("speed_step", 0.5, 1.01),
        ("speed_step", 9, 5.0),
        ("speed_step", 1.234, 1.23),
        ("volume_step_db", 0, 1.0),
        ("volume_step_db", 99, 40.0),
        ("volume_step_db", 6.5, 6.5),
        ("speed_step", True, None),
        ("speed_step", "2", None),
        ("volume_step_db", math.nan, None),
        ("volume_step_db", math.inf, None),
        ("volume_step_db", None, None),
    ],
)
def test_steps_are_clamped_to_the_settings_ranges_and_junk_is_refused(
    key: str, value: object, expected: object
) -> None:
    assert clamp_step(key, value) == expected


def test_quick_settings_clamp_a_hand_edited_config() -> None:
    config = {
        "speed_step": 0.1,
        "volume_step_db": "loud",
        "output_format": "ogg",
        "share_target": 1,
        "size_reduction_mode": "max",
        "size_reduction_bitrate_kbps": 999,
        "size_reduction_sample_rate_hz": 30000,
        "size_reduction_channels": "two",
    }
    assert quick_settings(config) == {
        "speed_step": 1.01,
        "volume_step_db": 15.0,
        "output_format": "source",
        "share_target": "litterbox",
        "size_reduction_mode": "normal",
        "size_reduction_bitrate_kbps": 320,
        "size_reduction_sample_rate_hz": 32000,
        "size_reduction_channels": 1,
    }


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("speed_step", 2.345, 2.35),
        ("volume_step_db", 99, 40.0),
        ("output_format", "flac", "flac"),
        ("output_format", "source", "source"),
        ("output_format", "ogg", None),
        ("output_format", 3, None),
        ("share_target", "catbox", "catbox"),
        ("share_target", "dropbox", None),
        ("size_reduction_mode", " Aggressive ", "aggressive"),
        ("size_reduction_mode", "max", None),
        ("size_reduction_bitrate_kbps", 8, 16),
        ("size_reduction_bitrate_kbps", 999, 320),
        ("size_reduction_bitrate_kbps", 64.0, 64),
        ("size_reduction_bitrate_kbps", 64.5, None),
        ("size_reduction_bitrate_kbps", True, None),
        ("size_reduction_sample_rate_hz", 30000, 32000),
        ("size_reduction_sample_rate_hz", 44100, 44100),
        ("size_reduction_sample_rate_hz", "44100", None),
        ("size_reduction_channels", 5, 2),
        ("size_reduction_channels", 0, 1),
        ("speed_step", "fast", None),
        ("nope", 1, None),
    ],
)
def test_a_promoted_value_is_checked_against_its_setting(key: str, value: object, expected: object) -> None:
    assert quick_value(key, value) == expected


def test_a_field_value_replaces_the_step_of_its_own_group_only() -> None:
    config = EditConfig()
    assert config.with_value("faster", 2).speed_step == 2.0
    assert config.with_value("faster", 2).volume_step_db == 15.0
    assert config.with_value("volume-down", 6).volume_step_db == 6.0
    assert config.with_value("volume-down", 6).speed_step == 1.5
    assert config.with_value("slower", 99).speed_step == 5.0
    assert config.with_value("slower", None) == config
    assert config.with_value("slower", "fast") == config


def test_a_field_value_drives_the_edit_and_its_status_like_the_original() -> None:
    config = EditConfig().with_value("slower", 2)
    assert EditState().apply("slower", config).speed == 0.5
    assert operation_summary("slower", config) == "Decreased speed to x2."
    config = EditConfig().with_value("volume-up", 6.5)
    assert EditState().apply("volume-up", config).volume_db == 6.5
    assert operation_summary("volume-up", config) == "Increased volume by 6.5 dB."
