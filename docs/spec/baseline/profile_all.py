"""Profile where the add-on spends time. Copied into e2e/ of a worktree and run as a test."""

import cProfile
import io
import json
import os
import pstats
import statistics
import time
from pathlib import Path

import aqt

from e2e.browser_workflow_helpers import add_basic_audio_note, close_browser
from e2e.editor_graph_helpers import _graph_state_js
from e2e.editor_note_helpers import _button_selector, _configure_ffmpeg, _open_editor, _wait_for_generated_mp3, _sound_filename
from e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition

OUT = Path(os.environ["AQE_MEASURE_OUT"])
NOTES = 6


def _value(web, js):
    out = []
    web.evalWithCallback(js, out.append)
    wait_for_condition(lambda: bool(out), timeout=30, message=js)
    return out[0]


def _poll_until(web, js, timeout=30):
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        if _value(web, js):
            return (time.perf_counter() - start) * 1000
        aqt.QApplication.processEvents()
    return None


FIELDS = "!!document.querySelector('.field-container')"
CONTROLS = "!!document.querySelector('.aqe-controls [data-aqe-command]')"


def _stats(profile, path_filter, limit=30):
    stream = io.StringIO()
    stats = pstats.Stats(profile, stream=stream)
    stats.sort_stats("cumulative").print_stats(path_filter, limit)
    return stream.getvalue()


def test_profile(anki_mw, ffmpeg_config):
    media = Path(anki_mw.col.media.dir())
    notes = []
    for i in range(NOTES):
        generate_tone(ffmpeg_config, media / f"prof_{i}.mp3", duration_s=3)
        notes.append(add_basic_audio_note(anki_mw, (f"prof_{i}.mp3",)))
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=False)
    result = {"fields": [], "controls": []}

    profile = cProfile.Profile()
    profile.enable()
    for i in range(6):
        start = time.perf_counter()
        editor, parent = _open_editor(anki_mw, notes[i % NOTES])
        fields = None
        while True:
            if fields is None and _value(editor.web, FIELDS):
                fields = (time.perf_counter() - start) * 1000
            if _value(editor.web, CONTROLS):
                result["controls"].append((time.perf_counter() - start) * 1000)
                result["fields"].append(fields)
                break
            aqt.QApplication.processEvents()
        editor.set_note(None)
        parent.close()
    profile.disable()
    result["open_profile"] = _stats(profile, "anki_audio_quick_editor")

    # Browser card switches, Python side.
    query = "nid:" + ",".join(str(note.id) for note in notes)
    browser = aqt.dialogs.open("Browser", anki_mw, search=(query,))
    browser.show()
    wait_for_condition(lambda: browser.isVisible() and browser.table.len() == NOTES, timeout=30, message="browser")
    profile = cProfile.Profile()
    switch_ms = []
    for k in range(20):
        note = notes[k % NOTES]
        start = time.perf_counter()
        profile.enable()
        browser.table.select_single_card(note.card_ids()[0])
        wait_for_condition(lambda: browser.editor.note and browser.editor.note.id == note.id, timeout=30, message="sel")
        profile.disable()
        _poll_until(browser.editor.web, CONTROLS)
        switch_ms.append((time.perf_counter() - start) * 1000)
    result["switch_to_controls_ms"] = statistics.median(switch_ms)
    result["switch_profile"] = _stats(profile, "anki_audio_quick_editor")
    close_browser(browser)

    # Graph and edit latency.
    graph_ms, edit_ms = [], []
    profile = cProfile.Profile()
    for i in range(3):
        editor, parent = _open_editor(anki_mw, notes[i])
        _poll_until(editor.web, CONTROLS)
        start = time.perf_counter()
        click_selector(editor.web, '[data-testid="aqe-button-0-graph"]', timeout=10)
        wait_for_js_condition(editor.web, _graph_state_js(), lambda s: bool(s) and (s.get("durationMs") or 0) > 0
                              and not s.get("loading", False), timeout=30)
        graph_ms.append((time.perf_counter() - start) * 1000)
        previous = _sound_filename(notes[i].fields[0])
        start = time.perf_counter()
        profile.enable()
        click_selector(editor.web, _button_selector("aqe:faster"), timeout=10)
        _wait_for_generated_mp3(notes[i], media, previous)
        profile.disable()
        edit_ms.append((time.perf_counter() - start) * 1000)
        editor.set_note(None)
        parent.close()
    result["graph_ms"] = graph_ms
    result["edit_faster_ms"] = edit_ms
    result["edit_profile"] = _stats(profile, "anki_audio_quick_editor", 40)
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
