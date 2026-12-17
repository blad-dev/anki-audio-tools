"""Faster as the original did it: accumulating speed, clamping, naming, status (F-OPS-01, -05, -08)."""

from __future__ import annotations

from datetime import datetime

from snappy_audio_editor.field_session import FieldSession
from snappy_audio_editor.operations import (
    EditState,
    SpeedConfig,
    faster_summary,
    make_output_stem,
    render_params,
)

NOW = datetime(2026, 12, 17, 20, 1, 2, 345678)


def test_faster_multiplies_by_the_step_rounds_to_hundredths_and_stops_at_max() -> None:
    config = SpeedConfig()
    speeds = []
    state = EditState()
    for _ in range(6):
        state = state.faster(config)
        speeds.append(state.speed)
    assert speeds == [1.5, 2.25, 3.38, 5.0, 5.0, 5.0]


def test_speed_config_reads_the_original_keys_with_defaults() -> None:
    assert SpeedConfig.from_config({}) == SpeedConfig(speed_step=1.5, min_speed=0.2, max_speed=5.0)
    assert SpeedConfig.from_config({"speed_step": 2, "max_speed": 3}).max_speed == 3.0
    assert EditState().faster(SpeedConfig.from_config({"speed_step": 2})).speed == 2.0


def test_render_params_render_the_base_file_with_the_accumulated_speed() -> None:
    state = EditState().faster(SpeedConfig()).faster(SpeedConfig())
    params = render_params("/media/clip.mp3", "/tmp/out", "clip__aqe_x", state, "source")
    assert params == {
        "source": "/media/clip.mp3",
        "output_dir": "/tmp/out",
        "output_stem": "clip__aqe_x",
        "steps": [{"op": "speed", "speed": 2.25}],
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


def test_faster_summary_shows_the_step_like_the_original() -> None:
    assert faster_summary(SpeedConfig()) == "Increased speed to x1.5."
    assert faster_summary(SpeedConfig(speed_step=2.0)) == "Increased speed to x2."


def test_a_newer_edit_makes_older_results_stale() -> None:
    session = FieldSession(note_id=7, ord=1, base_filename="clip.mp3")
    assert session.key == "7:1"
    first = session.begin_edit(session.state.faster(SpeedConfig()))
    second = session.begin_edit(session.state.faster(SpeedConfig()))
    assert not session.is_current(first)
    assert session.is_current(second)
    session.finish(second, "clip__aqe_new.mp3")
    assert session.current_filename == "clip__aqe_new.mp3"
    assert session.base_filename == "clip.mp3"
    assert session.state.speed == 1.5
    assert not session.is_current(second)
