"""Edits as the original did them: accumulating speed and volume, clamping, naming, status
(F-OPS-01, -05, -08, -09, F-STA-01)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from snappy_audio_editor.field_session import FieldSession
from snappy_audio_editor.operations import (
    EDIT_OPS,
    EditConfig,
    EditState,
    already_in_format,
    compress_params,
    compress_summary,
    convert_params,
    convert_summary,
    denoise_label,
    denoise_params,
    denoise_summary,
    loudness_params,
    make_output_stem,
    make_visualization_stem,
    operation_summary,
    pitch_hum_params,
    pitch_hum_summary,
    processing_status,
    region_params,
    region_summary,
    render_params,
    share_status,
    shorten_pauses_params,
    shorten_pauses_summary,
    source_info_text,
)
from snappy_audio_editor.toolbar import pause_settings

NOW = datetime(2026, 12, 17, 20, 1, 2, 345678)


def test_faster_multiplies_by_the_step_rounds_to_hundredths_and_stops_at_max() -> None:
    config = EditConfig()
    speeds = []
    state = EditState()
    for _ in range(6):
        state = state.apply("faster", config)
        speeds.append(state.speed)
    assert speeds == [1.5, 2.25, 3.38, 5.0, 5.0, 5.0]


def test_slower_divides_by_the_step_rounds_to_hundredths_and_stops_at_min() -> None:
    config = EditConfig()
    speeds = []
    state = EditState()
    for _ in range(5):
        state = state.apply("slower", config)
        speeds.append(state.speed)
    assert speeds == [0.67, 0.45, 0.3, 0.2, 0.2]
    assert state.apply("faster", config).speed == 0.3


def test_volume_steps_accumulate_and_stop_at_the_limits() -> None:
    config = EditConfig()
    up, down = EditState(), EditState()
    ups, downs = [], []
    for _ in range(4):
        up, down = up.apply("volume-up", config), down.apply("volume-down", config)
        ups.append(up.volume_db)
        downs.append(down.volume_db)
    assert ups == [15.0, 30.0, 40.0, 40.0]
    assert downs == [-15.0, -30.0, -40.0, -40.0]
    small = EditConfig(volume_step_db=2.345)
    assert EditState().apply("volume-up", small).volume_db == 2.35  # Python round(), as the original
    assert EditState().apply("volume-down", small).volume_db == -2.35
    both = EditState().apply("faster", config).apply("volume-down", config)
    assert (both.speed, both.volume_db) == (1.5, -15.0)


def test_unknown_operations_are_rejected() -> None:
    assert EDIT_OPS == ("slower", "faster", "volume-down", "volume-up")
    with pytest.raises(ValueError, match=r"^Unknown edit operation: louder$"):
        EditState().apply("louder", EditConfig())


def test_edit_config_reads_the_original_keys_with_defaults() -> None:
    assert EditConfig.from_config({}) == EditConfig(
        speed_step=1.5, min_speed=0.2, max_speed=5.0, volume_step_db=15.0, min_volume_db=-40.0, max_volume_db=40.0
    )
    assert EditConfig.from_config({"volume_step_db": 6, "min_volume_db": -12}).min_volume_db == -12.0
    assert EditConfig.from_config({"speed_step": 2, "max_speed": 3}).max_speed == 3.0
    assert EditState().apply("faster", EditConfig.from_config({"speed_step": 2})).speed == 2.0


def test_render_params_render_the_base_file_with_the_accumulated_speed() -> None:
    state = EditState().apply("faster", EditConfig()).apply("faster", EditConfig())
    params = render_params("/media/clip.mp3", "/tmp/out", "clip__aqe_x", state, "source")
    assert params == {
        "source": "/media/clip.mp3",
        "output_dir": "/tmp/out",
        "output_stem": "clip__aqe_x",
        "steps": [{"op": "volume", "db": 0.0}, {"op": "speed", "speed": 2.25}],
        "format": "source",
    }
    assert render_params("/a.wav", "/o", "s", EditState(), "bogus")["format"] == "source"


def test_output_names_follow_the_original_pattern() -> None:
    assert make_output_stem("clip.mp3", "source", now=NOW, token="abcdef12") == (
        "clip__aqe_20261217_200102_345678_abcdef12"
    )
    assert make_output_stem("Даии_青山 voice.mp3", "source", now=NOW, token="0" * 8).startswith("voice__aqe_")
    assert make_output_stem("日本.ogg", "source", now=NOW, token="0" * 8).startswith("audio__aqe_")
    long = make_output_stem("x" * 300 + ".flac", "source", now=NOW, token="0" * 8)
    assert len(long) + len(".flac") == 120
    assert len(make_output_stem("x" * 300 + ".mkv", "source", now=NOW, token="0" * 8)) + len(".mp3") == 120
    assert make_output_stem("a.b.mp3", "source", now=NOW, token="1" * 8).startswith("a_b__aqe_")


def test_render_params_carry_the_accumulated_volume() -> None:
    state = EditState().apply("volume-down", EditConfig()).apply("slower", EditConfig())
    assert render_params("/a.wav", "/o", "s", state, "mp3")["steps"] == [
        {"op": "volume", "db": -15.0},
        {"op": "speed", "speed": 0.67},
    ]


def test_summaries_show_the_configured_step_like_the_original() -> None:
    config = EditConfig()
    assert operation_summary("faster", config) == "Increased speed to x1.5."
    assert operation_summary("slower", config) == "Decreased speed to x1.5."
    assert operation_summary("faster", EditConfig(speed_step=2.0)) == "Increased speed to x2."
    assert operation_summary("slower", EditConfig(speed_step=1.255)) == "Decreased speed to x1.25."
    assert operation_summary("volume-up", config) == "Increased volume by 15 dB."
    assert operation_summary("volume-down", config) == "Decreased volume by 15 dB."
    assert operation_summary("volume-up", EditConfig(volume_step_db=7.5)) == "Increased volume by 7.5 dB."
    assert operation_summary("volume-down", EditConfig(volume_step_db=2.96)) == "Decreased volume by 3 dB."


def test_processing_status_shows_the_command_only_when_the_setting_is_on() -> None:
    argv = ["ffmpeg", "-y", "-i", "/media/my clip.mp3", "-filter:a", "atempo=1.500", "/tmp/out.mp3"]
    assert processing_status(argv, "Processing with ffmpeg", show_commands=False) == ("Processing with ffmpeg", "")
    command = "ffmpeg -y -i '/media/my clip.mp3' -filter:a atempo=1.500 /tmp/out.mp3"
    assert processing_status(argv, "Compressing audio", show_commands=True) == (
        f"Compressing audio: {command}",
        command,
    )


def test_a_newer_edit_makes_older_results_stale() -> None:
    session = FieldSession(note_id=7, ord=1, base_filename="clip.mp3")
    assert session.key == "7:1:0"  # C8: one session per audio file of the field
    assert FieldSession(note_id=7, ord=1, base_filename="b.mp3", index=2).key == "7:1:2"
    first = session.begin_edit(session.state.apply("faster", EditConfig()))
    second = session.begin_edit(session.state.apply("faster", EditConfig()))
    assert not session.is_current(first)
    assert session.is_current(second)
    session.finish(second, "clip__aqe_new.mp3", "Increased speed to x1.5.")
    assert session.current_filename == "clip__aqe_new.mp3"
    assert session.base_filename == "clip.mp3"
    assert session.state.speed == 1.5
    assert not session.is_current(second)


# --- Convert (F-TB-11, F-OPS-17) ---


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [
        ("clip.mp3", "mp3", "MP3"),
        ("clip.MP3", "mp3", "MP3"),
        ("clip.wav", "flac", None),
        ("clip.ogg", "source", "Same as source"),
        ("clip.amr", "source", "Same as source"),
        ("clip", "wav", None),
        ("clip.m4a", "m4a", "M4A"),
    ],
)
def test_converting_to_the_same_format_or_to_same_as_source_is_a_no_op(
    current: str, target: str, expected: str | None
) -> None:
    assert already_in_format(current, target) == expected


def test_the_convert_status_names_the_resulting_format() -> None:
    assert convert_summary("flac") == "Converted audio to FLAC."
    assert convert_summary("m4a") == "Converted audio to M4A."


def test_convert_renders_the_current_file_without_edit_steps() -> None:
    assert convert_params("/m/clip.wav", "/out", "clip__aqe_x", "flac") == {
        "source": "/m/clip.wav",
        "output_dir": "/out",
        "output_stem": "clip__aqe_x",
        "steps": [],
        "format": "flac",
    }


# --- Share (F-TB-09) ---


@pytest.mark.parametrize(
    ("target", "copied", "text"),
    [
        ("litterbox", True, "Copied Litterbox link for clip.mp3: https://x/clip.mp3"),
        ("catbox", True, "Copied Catbox link for clip.mp3: https://x/clip.mp3"),
        ("catbox", False, "Uploaded clip.mp3: https://x/clip.mp3"),
    ],
)
def test_the_share_status_says_where_the_link_is(target: str, copied: bool, text: str) -> None:
    assert share_status(target, "clip.mp3", "https://x/clip.mp3", copied=copied) == text


# --- Compress Audio (F-TB-12, F-OPS-18) ---


def test_compress_renders_the_current_file_as_mp3_with_the_fields_caps() -> None:
    caps = {
        "size_reduction_mode": "gentle",
        "size_reduction_bitrate_kbps": 96,
        "size_reduction_sample_rate_hz": 44100,
        "size_reduction_channels": 2,
    }
    assert compress_params("/m/clip.wav", "/out", "clip__aqe_x", caps) == {
        "source": "/m/clip.wav",
        "output_dir": "/out",
        "output_stem": "clip__aqe_x",
        "steps": [{"op": "compress", "mode": "gentle", "bitrate_kbps": 96, "sample_rate_hz": 44100, "channels": 2}],
        "format": "mp3",
    }


def test_compress_says_which_level_it_used() -> None:
    assert compress_summary("normal") == "Compressed audio with Normal level."
    assert compress_summary("aggressive") == "Compressed audio with Aggressive level."


@pytest.mark.parametrize(
    ("bit_rate", "sample_rate", "channels", "size", "text"),
    [
        (320_000, 44100, 2, 1_234_567, "Current: 320 kbps, 44100 Hz, channels 2, size 1.2 MB (1,234,567 bytes)"),
        (None, None, None, 512, "Current: unknown, unknown, channels unknown, size 512 bytes (512 bytes)"),
        (400, 8000, 1, 2048, "Current: 1 kbps, 8000 Hz, channels 1, size 2 KB (2,048 bytes)"),
        (64_000, 16000, 1, 0, "Current: 64 kbps, 16000 Hz, channels 1, size unknown"),
        (1_411_200, 44100, 2, 1024, "Current: 1411 kbps, 44100 Hz, channels 2, size 1 KB (1,024 bytes)"),
        (None, 8000, 1, 100 * 1024**3, "Current: unknown, 8000 Hz, channels 1, size 100 GB (107,374,182,400 bytes)"),
        (None, 8000, 1, 1024**5, "Current: unknown, 8000 Hz, channels 1, size 1024 TB (1,125,899,906,842,624 bytes)"),
    ],
)
def test_the_source_info_line_reads_like_the_originals(
    bit_rate: int | None, sample_rate: int | None, channels: int | None, size: int, text: str
) -> None:
    assert source_info_text(bit_rate, sample_rate, channels, size) == text


# --- Delete Region, Delete the rest (F-TB-18, F-OPS-21) ---


def test_denoise_renders_the_current_file_in_the_configured_format() -> None:
    params = denoise_params("/m/clip.ogg", "/out", "clip__aqe_x", "standard", "source", post_filter=True, limit_db=12)
    assert params == {
        "source": "/m/clip.ogg",
        "output_dir": "/out",
        "output_stem": "clip__aqe_x",
        "steps": [{"op": "denoise", "algorithm": "standard", "post_filter": True, "limit_db": 12}],
        "format": "source",
    }
    params = denoise_params("/m/clip.ogg", "/out", "x", "standard", "nonsense", post_filter=False, limit_db=12)
    assert (params["format"], params["steps"][0]["post_filter"]) == ("source", False)
    params = denoise_params("/m/clip.ogg", "/out", "x", "standard", "mp3", post_filter=False, limit_db=12)
    assert params["format"] == "mp3"
    assert denoise_summary("standard", 12) == "Cleaned audio: Standard."
    assert denoise_summary("rnnoise", 6) == "Cleaned audio: Light, fast."
    assert denoise_summary("voice_only", 12) == "Cleaned audio: Voice without music."
    assert denoise_label("voice_only") == "Separating the voice from the music"
    assert denoise_label("rnnoise") == "Denoising: Light, fast"
    assert denoise_summary("dpdfnet", 18) == "Cleaned audio: Speech, strong (Aggressive)."


def test_pitch_hum_renders_the_current_file_with_the_graphs_settings() -> None:
    graph = {"voice_range": "bass", "connect_short_dropouts_ms": 240}
    assert pitch_hum_params("/m/clip.ogg", "/out", "x", "pitch_tier", graph, "flac") == {
        "source": "/m/clip.ogg",
        "output_dir": "/out",
        "output_stem": "x",
        "steps": [{"op": "pitch_hum", "mode": "pitch_tier", "settings": graph}],
        "format": "flac",
    }
    assert pitch_hum_params("/m/clip.ogg", "/out", "x", "direct", graph, None)["format"] == "source"
    assert pitch_hum_summary("direct") == "Rendered pitch hum with Pitch-to-hum mode."
    assert pitch_hum_summary("pitch_tier") == "Rendered pitch hum with PitchTier mode."


def test_shorten_pauses_tells_the_engine_its_numbers_and_notes_the_settings_it_ran_with() -> None:
    pauses = pause_settings({"pause_aggressiveness": "gentle", "pause_silencedetect_threshold_db": -35})
    config = {"output_format": "mp3", "min_speed": 0.5, "max_speed": 3.0}
    params = shorten_pauses_params("/m/clip.ogg", "/out", "x", pauses, config, "/a/run", NOW, limit_db=6)
    (step,) = params["steps"]
    artifacts = step.pop("artifacts")
    assert step == {
        "op": "shorten_pauses",
        "detector": "silencedetect",
        "aggressiveness": "gentle",
        "threshold": -35.0,
        "min_silence_seconds": 0.45,
        "min_speech_seconds": 0.12,
        "preprocess_denoise": True,
        "limit_db": 6,
    }
    assert params["format"] == "mp3"
    assert artifacts["dir"] == "/a/run"
    assert artifacts["created_at"] == NOW.astimezone(UTC).isoformat()
    assert artifacts["config"] == {
        "ffmpeg_path": "",
        "deep_filter_post_filter": True,
        **pauses,
        "speed": {"min": 0.5, "max": 3.0},
        "output_format": "mp3",
    }
    assert shorten_pauses_summary("aggressive") == "Shortened pauses with Aggressive level."


def test_shorten_pauses_gives_silero_its_own_numbers() -> None:
    pauses = pause_settings(
        {
            "pause_detection_algorithm": "silero_vad",
            "pause_silencedetect_threshold_db": -35,
            "pause_silero_min_silence_seconds": 0.6,
        }
    )
    params = shorten_pauses_params("/m/clip.ogg", "/out", "x", pauses, {}, "/a/run", NOW, limit_db=6)
    assert (params["source"], params["output_dir"], params["output_stem"]) == ("/m/clip.ogg", "/out", "x")
    assert params["format"] == "source"
    noted = params["steps"][0]["artifacts"]["config"]
    assert (noted["output_format"], noted["speed"]) == ("source", {"min": 0.2, "max": 5.0})  # the defaults
    step = {key: value for key, value in params["steps"][0].items() if key != "artifacts"}
    assert step == {
        "op": "shorten_pauses",
        "detector": "silero_vad",
        "aggressiveness": "normal",
        "threshold": 0.5,
        "min_silence_seconds": 0.6,
        "min_speech_seconds": 0.1,
        "preprocess_denoise": False,
        "limit_db": 6,
    }


def test_region_edits_render_the_current_file_in_its_own_format() -> None:
    assert region_params("/m/clip.ogg", "/out", "clip__aqe_x", 500, 1250, keep=True) == {
        "source": "/m/clip.ogg",
        "output_dir": "/out",
        "output_stem": "clip__aqe_x",
        "steps": [{"op": "region", "start_ms": 500, "end_ms": 1250, "keep": True}],
        "format": "source",
    }


def test_region_edits_follow_the_configured_output_format_and_ignore_an_invalid_one() -> None:
    def fmt(value: object) -> str:
        return region_params("/m/clip.ogg", "/out", "x", 0, 9, value, keep=False)["format"]

    assert [fmt("wav"), fmt("exe"), fmt(None)] == ["wav", "source", "source"]


def test_region_edits_say_what_they_did_like_the_original() -> None:
    assert region_summary(500, 1250, keep=False) == "Deleted selection 500-1250 ms."
    assert region_summary(500, 1250, keep=True) == "Kept only selection 500-1250 ms."
    assert region_summary(500, 1250, keep=True, beside=True) == "Copied selection 500-1250 ms into a new file."


def test_an_edit_keeps_the_pauses_cut() -> None:
    cut = EditState(pauses=(("pause_aggressiveness", "gentle"),))
    for op in EDIT_OPS:
        assert cut.apply(op, EditConfig()).pauses == cut.pauses


def test_shorten_pauses_ignores_an_invalid_format_and_notes_a_filter_that_is_off() -> None:
    config = {"output_format": "exe", "deep_filter_post_filter": False}
    params = shorten_pauses_params("/m/a.ogg", "/out", "x", pause_settings({}), config, "/a/run", NOW, limit_db=6)
    assert params["format"] == "source"
    assert params["steps"][0]["artifacts"]["config"]["deep_filter_post_filter"] is False


@pytest.mark.parametrize(
    ("source", "output_format", "extension"),
    [
        (".mp3", "flac", ".flac"),
        (".flac", "mp3", ".mp3"),
        (".flac", "m4a", ".m4a"),
        (".flac", "wav", ".wav"),
        (".flac.", "source", ".flac"),  # Anki's names may end in dots and spaces
        (".aiff", "source", ".mp3"),
    ],
)
def test_a_long_name_leaves_room_for_the_new_extension(source: str, output_format: str, extension: str) -> None:
    stem = make_output_stem("x" * 300 + source, output_format, now=NOW, token="0" * 8)
    assert len(stem + extension) == 120


def test_new_files_keep_hyphens_and_get_a_name_of_their_own() -> None:
    names = [make_output_stem("a-b_c.mp3", "source") for _ in range(2)]
    assert names[0] != names[1]
    assert re.fullmatch(r"a-b_c__aqe_\d{8}_\d{6}_\d{6}_[0-9a-f]{8}", names[0])
    assert len(make_visualization_stem("x" * 300 + ".mp3", NOW) + ".svg") == 120


@pytest.mark.parametrize(("chosen", "made"), [("mp3", "mp3"), ("wma", "source"), (None, "source")])
def test_the_same_loudness_keeps_the_format_that_is_set(chosen: object, made: str) -> None:
    assert loudness_params("/m/a.ogg", "/out", "x", chosen) == {
        "source": "/m/a.ogg",
        "output_dir": "/out",
        "output_stem": "x",
        "steps": [{"op": "loudness"}],
        "format": made,
    }
