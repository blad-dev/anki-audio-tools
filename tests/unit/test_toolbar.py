"""The configurable toolbar and the speed/volume quick settings (F-TB-01..03, F-TB-16, F-TB-17, F-SPL-01..04)."""

from __future__ import annotations

import math

import pytest
from snappy_audio_editor.operations import EditConfig, EditState, clamp_step, operation_summary
from snappy_audio_editor.toolbar import (
    DEFAULT_EDITOR_BUTTON_MODES,
    DEFAULT_VISIBLE_EDITOR_BUTTONS,
    graph_settings,
    quick_settings,
    quick_value,
    toolbar_buttons,
)

# The original's graph defaults (config.json; F-GRA-11).
GRAPH_DEFAULTS = {
    "graph_voice_range": "general",
    "graph_recording_condition": "auto",
    "graph_smoothness": "very_smooth",
    "graph_voice_lock": "balanced",
    "graph_connect_short_dropouts_ms": 240,
}


PAUSE_DEFAULTS = {
    "pause_aggressiveness": "normal",
    "pause_detection_algorithm": "silencedetect",
    "pause_silencedetect_threshold_db": -45.0,
    "pause_silencedetect_min_silence_seconds": 0.3,
    "pause_silencedetect_min_speech_seconds": 0.1,
    "pause_silencedetect_preprocess_denoise": True,
    "pause_silero_threshold": 0.5,
    "pause_silero_min_silence_seconds": 0.45,
    "pause_silero_min_speech_seconds": 0.1,
    "pause_silero_preprocess_denoise": False,
    "pitch_hum_mode": "direct",
    "chorusing_auto_advance_by_default": False,
    "chorusing_auto_advance_repeats": 3,
    "playback_speed_percent": 100,
    "voice_recording_countdown_seconds": 0,
    "compare_after_recording": False,
}


def test_defaults_are_the_originals_17_visible_commands_and_our_three_and_per_command_modes() -> None:
    assert len(DEFAULT_VISIBLE_EDITOR_BUTTONS) == 24
    assert "aqe:record-voice" in DEFAULT_VISIBLE_EDITOR_BUTTONS
    assert "aqe:volume-up" not in DEFAULT_VISIBLE_EDITOR_BUTTONS
    assert DEFAULT_EDITOR_BUTTON_MODES["aqe:slower"] == "icon"
    assert DEFAULT_EDITOR_BUTTON_MODES["aqe:preset"] == "text"
    assert len(DEFAULT_EDITOR_BUTTON_MODES) == 28


def test_the_default_toolbar_shows_the_built_commands_as_icons_and_hides_volume() -> None:
    assert toolbar_buttons({}) == [
        {"command": "play", "mode": "icon"},
        {"command": "graph", "mode": "icon"},
        {"command": "show-file", "mode": "icon"},
        {"command": "share", "mode": "icon"},
        {"command": "copy-file", "mode": "icon"},
        {"command": "preset", "mode": "text"},
        {"command": "denoise", "mode": "text"},
        {"command": "remove-pauses", "mode": "text"},
        {"command": "slower", "mode": "icon"},
        {"command": "faster", "mode": "icon"},
        {"command": "loudness", "mode": "icon"},
        {"command": "chorusing-back", "mode": "icon"},
        {"command": "chorusing-forward", "mode": "icon"},
        {"command": "record-voice", "mode": "icon"},
        {"command": "play-recording", "mode": "icon"},
        {"command": "share-recording", "mode": "icon"},
        {"command": "show-recording-file", "mode": "icon"},
        {"command": "reduce-size", "mode": "text"},
        {"command": "undo", "mode": "icon"},
        {"command": "redo", "mode": "icon"},
        {"command": "settings", "mode": "icon"},
        {"command": "copy-selection", "mode": "icon"},
        {"command": "delete-selection", "mode": "icon"},
        {"command": "delete-rest", "mode": "icon"},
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
        "denoise_algorithm": "standard",
        "dpdfnet_attn_limit_db": 12,
        **PAUSE_DEFAULTS,
        **GRAPH_DEFAULTS,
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
        "denoise_algorithm": "standard",
        "dpdfnet_attn_limit_db": 12,
        **PAUSE_DEFAULTS,
        **GRAPH_DEFAULTS,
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
        "denoise_algorithm": "standard",
        "dpdfnet_attn_limit_db": 12,
        **PAUSE_DEFAULTS,
        **GRAPH_DEFAULTS,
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
        ("graph_voice_range", "child", "child"),
        ("graph_voice_range", "soprano", None),
        ("graph_recording_condition", "very_noisy", "very_noisy"),
        ("graph_smoothness", "raw", "raw"),
        ("graph_voice_lock", "stable", "stable"),
        ("graph_voice_lock", 1, None),
        ("graph_connect_short_dropouts_ms", 90, 90),
        ("graph_connect_short_dropouts_ms", 90.4, 90),
        ("graph_connect_short_dropouts_ms", 900, 500),
        ("graph_connect_short_dropouts_ms", -30, 0),
        ("graph_connect_short_dropouts_ms", "90", None),
        ("graph_connect_short_dropouts_ms", True, None),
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


def test_graph_settings_start_from_the_config_and_hand_edited_values_fall_back_to_the_defaults() -> None:
    config = {"graph_voice_range": "low", "graph_smoothness": "jagged", "graph_connect_short_dropouts_ms": 9999}
    assert quick_settings(config) == {
        **quick_settings({}),
        "graph_voice_range": "low",
        "graph_connect_short_dropouts_ms": 500,
    }


def test_the_engine_gets_the_fields_graph_settings_checked_and_the_saved_ones_for_anything_invalid() -> None:
    config = {"graph_voice_range": "high", "graph_connect_short_dropouts_ms": 120}
    assert graph_settings(config, None) == {
        "voice_range": "high",
        "recording_condition": "auto",
        "smoothness": "very_smooth",
        "voice_lock": "balanced",
        "connect_short_dropouts_ms": 120,
    }
    requested = {
        "voice_range": "child",
        "recording_condition": "loud",
        "smoothness": "raw",
        "connect_short_dropouts_ms": 90,
    }
    assert graph_settings(config, requested) == {
        "voice_range": "child",
        "recording_condition": "auto",
        "smoothness": "raw",
        "voice_lock": "balanced",
        "connect_short_dropouts_ms": 90,
    }


def test_dpdfnets_aggressiveness_snaps_to_its_levels_as_the_originals() -> None:
    limits = [quick_value("dpdfnet_attn_limit_db", value) for value in (6, 12.0, 18, 0, 9, 14, 100)]
    assert limits == [6, 12, 18, 6, 12, 12, 18]
    assert [quick_value("dpdfnet_attn_limit_db", value) for value in (True, "x", None, float("nan"))] == [None] * 4
    assert quick_settings({"dpdfnet_attn_limit_db": "x"})["dpdfnet_attn_limit_db"] == 12


def test_pause_numbers_without_a_saved_value_follow_the_saved_level() -> None:
    aggressive = quick_settings({"pause_aggressiveness": " Aggressive ", "pause_silencedetect_min_silence_seconds": 2})
    assert aggressive["pause_aggressiveness"] == "aggressive"
    assert aggressive["pause_silencedetect_threshold_db"] == -52.0
    assert aggressive["pause_silencedetect_min_silence_seconds"] == 2.0
    assert aggressive["pause_silencedetect_min_speech_seconds"] == 0.04
    assert (
        quick_settings({"pause_silencedetect_preprocess_denoise": False})["pause_silencedetect_preprocess_denoise"]
        is False
    )
    # Silero's numbers follow the same level, whichever detector is chosen.
    assert aggressive["pause_silero_threshold"] == 0.85
    assert aggressive["pause_silero_min_silence_seconds"] == 0.15
    assert aggressive["pause_silero_min_speech_seconds"] == 0.04


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("threshold_db", -120, -100.0),
        ("threshold_db", 5, 0.0),
        ("threshold_db", -35.5, -35.5),
        ("threshold_db", True, None),
        ("threshold_db", "-35", None),
        ("min_silence_seconds", 0, 0.01),
        ("min_silence_seconds", 0.12345, 0.123),
        ("min_speech_seconds", 99, 10.0),
        ("min_speech_seconds", float("nan"), None),
        ("preprocess_denoise", False, False),
        ("preprocess_denoise", 0, None),
    ],
)
def test_pause_numbers_are_clamped_as_the_originals(key: str, value: object, expected: object) -> None:
    result = quick_value(f"pause_silencedetect_{key}", value)
    assert result == expected and type(result) is type(expected)


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("threshold", -1, 0.0),
        ("threshold", 5, 1.0),
        ("threshold", 0.55, 0.55),
        ("threshold", "0.5", None),
        ("min_silence_seconds", 0.12345, 0.123),
        ("min_speech_seconds", 99, 10.0),
        ("preprocess_denoise", True, True),
        ("preprocess_denoise", 1, None),
    ],
)
def test_sileros_numbers_are_clamped_as_the_originals(key: str, value: object, expected: object) -> None:
    result = quick_value(f"pause_silero_{key}", value)
    assert result == expected and type(result) is type(expected)


@pytest.mark.parametrize(
    ("value", "saved"), [(0, 1), (7.4, 7), (99, 20), (True, None), ("3", None), (float("nan"), None)]
)
def test_the_passes_before_auto_advance_stay_between_1_and_20(value: object, saved: int | None) -> None:
    assert quick_value("chorusing_auto_advance_repeats", value) == saved


def test_auto_advance_is_on_only_when_the_config_says_true() -> None:
    assert [
        quick_settings({"chorusing_auto_advance_by_default": value})["chorusing_auto_advance_by_default"]
        for value in (True, 1, "yes")
    ] == [True, False, False]
    assert [quick_value("chorusing_auto_advance_by_default", value) for value in (False, 1)] == [False, None]


@pytest.mark.parametrize(
    ("value", "saved"), [(0, 0), (3, 3), (2.6, 3), (-1, 0), (99, 10), (False, None), ("3", None), (None, None)]
)
def test_the_recording_countdown_stays_between_0_and_10_seconds(value: object, saved: int | None) -> None:
    key = "voice_recording_countdown_seconds"
    assert quick_value(key, value) == saved
    assert quick_settings({key: value})[key] == (saved or 0)  # type: ignore[literal-required]


@pytest.mark.parametrize("one", ["record-voice", "play-recording", "share-recording", "show-recording-file"])
def test_any_recording_button_shows_the_whole_recording_panel(one: str) -> None:
    config = {"visible_editor_buttons": ["aqe:pitch-hum", f"aqe:{one}", "aqe:chorusing-previous"]}
    assert [button["command"] for button in toolbar_buttons(config)] == [
        "chorusing-forward",
        "record-voice",
        "play-recording",
        "share-recording",
        "show-recording-file",
        "pitch-hum",
    ]


def test_the_saved_pitch_hum_mode_is_used() -> None:
    assert quick_settings({"pitch_hum_mode": "pitch_tier"})["pitch_hum_mode"] == "pitch_tier"
    assert quick_settings({"pitch_hum_mode": "loud"})["pitch_hum_mode"] == "direct"


def test_the_comparison_after_recording_is_off_until_chosen() -> None:
    chosen = [
        quick_settings({"compare_after_recording": value})["compare_after_recording"] for value in (True, False, 1)
    ]
    assert chosen == [True, False, False]
