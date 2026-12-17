"""Note load: which fields get controls, and the ≤ 1 KB bootstrap (SPEC §5.3, §5.5, F-FLD-01..02)."""

from __future__ import annotations

import json

from snappy_audio_editor.editor_mount import audio_fields, bootstrap_js

URL = "/_addons/1000000003/web/editor-core.js"


def test_each_field_with_a_supported_first_reference_gets_controls() -> None:
    fields = [
        "Prompt [sound:a.mp3]",
        "no audio",
        "[sound:movie.mp4] then [sound:b.mp3]",
        "[sound:movie.mp4]",
        "[sound:first]one.opus] and [sound:second.ogg]",
        "x [sound:amp&amp;name.WAV]",
    ]
    assert audio_fields(fields) == [
        {"ord": 0, "filename": "a.mp3"},
        {"ord": 2, "filename": "b.mp3"},  # the original's select_first_sound_reference skips unsupported ones
        {"ord": 4, "filename": "first]one.opus"},
        {"ord": 5, "filename": "amp&name.WAV"},
    ]


def test_bootstrap_mounts_or_queues_and_loads_the_core_once() -> None:
    data = {"note": "7", "fields": [{"ord": 0, "filename": "a.mp3"}]}
    js = bootstrap_js(data, URL)
    assert len(js.encode()) <= 1024
    assert json.dumps(data, separators=(",", ":")) in js
    assert URL in js
    assert "__snappyQ" in js and "__snappy.mount" in js


def test_a_note_without_audio_only_clears_controls_and_loads_nothing() -> None:
    js = bootstrap_js({"note": "8", "fields": []}, URL)
    assert URL not in js
    assert "__snappy" in js


def test_the_bootstrap_stays_under_1_kb_for_a_typical_note() -> None:
    fields = [
        {"ord": index, "filename": f"sentence_{index}__aqe_20261217_200102_345678_abcdef12.mp3"} for index in range(4)
    ]
    assert len(bootstrap_js({"note": "123456789", "fields": fields}, URL).encode()) <= 1024


def test_filenames_cannot_break_out_of_the_script() -> None:
    js = bootstrap_js({"note": "1", "fields": [{"ord": 0, "filename": "</script><b>x.mp3"}]}, URL)
    assert "</script>" not in js
