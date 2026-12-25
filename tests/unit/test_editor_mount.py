"""Note load: which fields get controls, and the ≤ 1 KB bootstrap (SPEC §5.3, §5.5, F-FLD-01..02)."""

from __future__ import annotations

import json

import pytest
from snappy_audio_editor.editor_mount import (
    audio_fields,
    bootstrap_js,
    marker_settings,
    play_settings,
    play_value,
    settings_js,
)

URL = "/_addons/1000000003/web/editor-core.js"


def test_each_field_with_a_supported_reference_gets_controls_for_all_its_supported_files() -> None:
    fields = [
        "Prompt [sound:a.mp3]",
        "no audio",
        "[sound:movie.mp4] then [sound:b.mp3]",
        "[sound:movie.mp4]",
        "[sound:first]one.opus] and [sound:second.ogg]",
        "x [sound:amp&amp;name.WAV]",
    ]
    assert audio_fields(fields) == [
        {"ord": 0, "files": ["a.mp3"]},
        {"ord": 2, "files": ["b.mp3"]},  # unsupported references are skipped, as in the original (F-FLD-02)
        {"ord": 4, "files": ["first]one.opus", "second.ogg"]},  # several files get one picker (SPEC C8)
        {"ord": 5, "files": ["amp&name.WAV"]},
    ]


def test_bootstrap_mounts_or_queues_and_loads_the_core_once() -> None:
    data = {"note": "7", "fields": [{"ord": 0, "files": ["a.mp3"]}]}
    js = bootstrap_js(data, URL)
    assert len(js.encode()) <= 1024
    assert json.dumps(data, separators=(",", ":")) in js
    assert URL in js
    assert "__snappyQ" in js and "__snappy.mount" in js


def test_the_config_rides_along_only_when_given_and_every_mount_merges_the_page_copy() -> None:
    # SPEC §5.3: per-switch data stays small; each distinct literal the page compiles stays in its heap (P9).
    data = {"note": "7", "fields": [{"ord": 0, "files": ["a.mp3"]}]}
    config = {"play": {"repeat": True, "pause": 0.0}, "quick": {"speed_step": 0.1}}
    first = bootstrap_js(data, URL, config)
    later = bootstrap_js(data, URL)
    assert first.startswith("window.__snappyC=" + json.dumps(config, separators=(",", ":")) + ";")
    assert "window.__snappyC=" not in later and "Object.assign({},w.__snappyC,d)" in later
    empty = bootstrap_js({"note": "8", "fields": []}, URL, config)
    assert empty.startswith("window.__snappyC=") and "__snappyC" in empty.split(";", 1)[1]


def test_a_note_without_audio_only_clears_controls_and_loads_nothing() -> None:
    js = bootstrap_js({"note": "8", "fields": []}, URL)
    mount = '__snappy.mount(Object.assign({},window.__snappyC,{"note":"8","fields":[]}))'
    assert js == f"window.__snappy?{mount}:window.__snappyQ=[];"  # nor shows the one before, still waiting for it


def test_the_bootstrap_stays_under_1_kb_for_a_typical_note() -> None:
    fields = [
        {"ord": index, "files": [f"sentence_{index}__aqe_20261217_200102_345678_abcdef12.mp3"]} for index in range(4)
    ]
    assert len(bootstrap_js({"note": "123456789", "fields": fields}, URL).encode()) <= 1024


def test_filenames_cannot_break_out_of_the_script() -> None:
    js = bootstrap_js({"note": "1", "fields": [{"ord": 0, "files": ["</script><b>x.mp3"]}]}, URL)
    assert "</script>" not in js
    names = ["</script><b>x.mp3", "line\u2028and\u2029paragraph.mp3", "青山.mp3"]
    js = bootstrap_js({"note": "1", "fields": [{"ord": 0, "files": names}]}, URL)
    literal = js[js.index('{"note"') : js.rindex("}") + 1]
    assert json.loads(literal)["fields"][0]["files"] == names
    assert "青山" in literal and not {"\u2028", "\u2029"} & set(literal)  # no longer than it need be


def test_play_settings_default_to_one_pass_without_a_pause() -> None:
    # F-PLY-02, F-TB-06: the original's shipped defaults.
    assert play_settings({}) == {"repeat": False, "pause": 0.0}


@pytest.mark.parametrize(
    ("pause", "expected"),
    [(2.34, 2.3), (-1, 0.0), (11, 10.0), (3, 3.0), (True, 0.0), ("2", 0.0), (None, 0.0)],
)
def test_play_settings_clamp_the_pause_to_0_to_10_seconds_like_the_original(pause: object, expected: float) -> None:
    assert play_settings({"repeat_playback_by_default": False, "repeat_pause_seconds": pause}) == {
        "repeat": False,
        "pause": expected,
    }


@pytest.mark.parametrize(
    ("key", "value", "saved"),
    [
        ("repeat_playback_by_default", False, False),
        ("repeat_playback_by_default", 1, None),
        ("repeat_pause_seconds", 2.44, 2.4),
        ("repeat_pause_seconds", 99, 10.0),
        ("repeat_pause_seconds", True, None),
        ("repeat_pause_seconds", float("nan"), None),
        ("repeat_pause_seconds", "2", None),
    ],
)
def test_the_play_popover_saves_only_values_of_its_settings(key: str, value: object, saved: object) -> None:
    # F-SPL-03, F-SPL-04: the page's values are checked before they reach the config.
    assert play_value(key, value) == saved
    assert type(play_value(key, value)) is type(saved)


def test_the_markers_are_always_there_and_the_shift_buttons_when_the_setting_turns_them_on() -> None:
    # F-CHO-04: auto-advance moves from marker to marker with Back, Forward and the shift buttons all hidden.
    assert marker_settings({}) == {"markers": 500}
    config = {"selection_marker_shift_buttons_enabled": False, "chorusing_marker_interval_ms": 200}
    assert marker_settings(config) == {"markers": 200}


@pytest.mark.parametrize(
    ("interval", "expected"),
    [(200, 200), (1, 50), (99_999, 10_000), (250.6, 251), (None, 500), (True, 500), ("200", 500)],
)
def test_the_marker_interval_is_kept_between_50_ms_and_10_s_like_the_original(interval: object, expected: int) -> None:
    config = {"selection_marker_shift_buttons_enabled": True, "chorusing_marker_interval_ms": interval}
    assert marker_settings(config) == {"markers": expected, "shift": True}


def test_new_settings_reach_the_note_shown_or_the_one_that_waits() -> None:
    assert settings_js({"a": "</b>"}) == (
        'window.__snappyC={"a":"\\u003c/b>"};window.__snappy?__snappy.adopt(__snappyC):'
        "window.__snappyQ=(window.__snappyQ||[]).map(d=>Object.assign({},__snappyC,{note:d.note,fields:d.fields}));"
    )
