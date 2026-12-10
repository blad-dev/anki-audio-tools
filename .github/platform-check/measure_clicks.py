"""Measure play, pause and the pauses of the page in between, several times in one Anki.

run_focus.py copies this file into e2e/ of both versions, where it runs as a test.
"""

import json
import os
import statistics
from pathlib import Path

import e2e.test_editor_playback_workflow as workflow
from e2e.editor_note_helpers import _basic_audio_note, _button_selector, _configure_ffmpeg, _open_editor
from e2e.helpers import click_selector, generate_tone, run_js, wait_for_js_condition

WATCH = """(() => {
  const channel = new MessageChannel();
  window.__hb = {last: performance.now(), gaps: []};
  window.__clicks = [];
  document.addEventListener('click', () => __clicks.push(performance.now()), true);
  channel.port1.onmessage = () => {
    const now = performance.now(), gap = now - __hb.last;
    if (gap > 4) __hb.gaps.push([now, gap]);
    __hb.last = now;
    setTimeout(() => channel.port2.postMessage(0), 0);
  };
  channel.port2.postMessage(0);
  return 1;
})()"""


def test_measure(anki_mw, ffmpeg_config):
    media = Path(anki_mw.col.media.dir())
    source = media / "click_source.wav"
    generate_tone(ffmpeg_config, source, duration_s=2.0)
    note = _basic_audio_note(anki_mw, source.name)
    _configure_ffmpeg(anki_mw, ffmpeg_config)
    play = _button_selector("aqe:play")
    rows = []
    for _ in range(8):
        editor, parent = _open_editor(anki_mw, note)

        def wait_for_state(check, editor=editor):
            wait_for_js_condition(
                editor.web, workflow._graph_state_js(), lambda state: state is not None and check(state), timeout=10.0
            )

        workflow._click_graph_and_wait(editor, lambda value: value["sourceFilename"] == source.name)
        workflow._install_html_audio_test_driver(editor)
        run_js(editor.web, WATCH)
        click_selector(editor.web, play, timeout=5.0)
        wait_for_state(lambda state: state["progressMs"] > 120)
        wait_for_state(lambda state: state["timecodeFlagVisible"] and state["timecodeFlagPitch"].endswith(" Hz"))
        click_selector(editor.web, play, timeout=5.0)
        wait_for_state(lambda state: state["playbackState"] == "paused")
        out = wait_for_js_condition(editor.web, "({clicks: __clicks, gaps: __hb.gaps})", timeout=10.0)
        first, second = out["clicks"][:2]
        gaps = [gap for at, gap in out["gaps"] if at > first]
        rows.append((second - first, sum(gaps), max(gaps, default=0)))
        editor.set_note(None)
        parent.close()
    names = ("play click to pause click", "blocked from play to pause", "longest pause from play to pause")
    result = {name: statistics.median(row[i] for row in rows) for i, name in enumerate(names)}
    Path(os.environ["AQE_MEASURE_OUT"]).write_text(json.dumps(result), encoding="utf-8")
