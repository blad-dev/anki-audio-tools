"""Measure the clicks on Play in the two tests that failed only with the changed code on Macs.

run_focus.py copies this file into e2e/ of both versions, where it runs as a test.
Writes lists of values, one value per editor that was opened.
"""

import json
import os
import time
from collections import defaultdict
from pathlib import Path

from PyQt6.QtWidgets import QApplication

import e2e.test_editor_playback_workflow as workflow
from e2e.editor_note_helpers import _basic_audio_note, _button_selector, _configure_ffmpeg, _open_editor
from e2e.helpers import click_selector, generate_tone, run_js, wait_for_js_condition

# Remembers long pauses of the page, and when it handled the click and stopped playing.
WATCH = """(() => {
  window.__m = {last: performance.now(), longest: 0, click: null, end: null, polls: []};
  setInterval(() => {
    const now = performance.now();
    __m.longest = Math.max(__m.longest, now - __m.last);
    __m.last = now;
  }, 10);
  document.addEventListener('click', () => { __m.click ??= performance.now(); }, true);
  document.addEventListener('ended', () => { __m.end ??= performance.now(); }, true);
  return 1;
})()"""


class Process:
    """Remembers the longest time in which Qt handled no events."""

    def __init__(self):
        self.longest = 0.0
        self.original = QApplication.processEvents

    def __enter__(self):
        def timed(*args):
            start = time.perf_counter()
            self.original(*args)
            self.longest = max(self.longest, time.perf_counter() - start)

        QApplication.processEvents = timed
        return self

    def __exit__(self, *_):
        QApplication.processEvents = self.original


def test_measure(anki_mw, ffmpeg_config):
    media = Path(anki_mw.col.media.dir())
    source = media / "play_source.wav"
    generate_tone(ffmpeg_config, source, duration_s=1.0)
    note = _basic_audio_note(anki_mw, source.name)
    _configure_ffmpeg(anki_mw, ffmpeg_config)
    play = _button_selector("aqe:play")
    out = defaultdict(list)

    def wait_for_state(editor, check, timeout=15.0):
        return wait_for_js_condition(
            editor.web, workflow._graph_state_js(), lambda state: state is not None and check(state), timeout=timeout
        )

    def without_graph():
        """Same steps as test_play_without_graph_shown_uses_html_pause_button_until_playback_ends."""
        with Process() as process:
            editor, parent = _open_editor(anki_mw, note)
            wait_for_state(editor, lambda state: state["hidden"] is True and state["playButtonLabel"] == "Play")
            run_js(editor.web, WATCH)
            workflow._install_html_audio_test_driver(editor)
            run_js(
                editor.web,
                "window.__aqeSetFieldStateForTest?.(0, { graph: { durationMs: 1000 }, playback: { endMs: 1000 } })",
            )
            wait_for_state(editor, lambda state: state["durationMs"] == 1000)
            start = time.perf_counter()
            click_selector(editor.web, play, timeout=30.0)
            out["without graph: wait for the click"].append((time.perf_counter() - start) * 1000)
            longest = wait_for_js_condition(editor.web, "__m.longest", timeout=15.0)
        out["without graph: longest pause of the page"].append(longest)
        out["without graph: longest pause of Anki"].append(process.longest * 1000)
        editor.set_note(None)
        parent.close()

    def from_70_percent():
        """Same steps as test_drag_to_70_percent_play_starts_html_audio_at_cursor."""
        editor, parent = _open_editor(anki_mw, note)
        workflow._click_graph_and_wait(editor, lambda value: value["sourceFilename"] == source.name)
        workflow._install_html_audio_test_driver(editor)
        workflow._drag_cursor_to_ratio(editor, 0.70)
        wait_for_state(editor, lambda state: 650 <= state["anchorMs"] <= 750)
        run_js(editor.web, WATCH)
        with Process() as process:
            click_selector(editor.web, play, timeout=30.0)
            answers = []
            state_js = workflow._graph_state_js().strip().rstrip(";")
            deadline = time.perf_counter() + 1.5
            while time.perf_counter() < deadline:
                answer = []
                run_js(
                    editor.web,
                    f"(() => {{ const at = performance.now(); const s = ({state_js}); return [at, s && s.playbackState]; }})()",
                    answer.append,
                )
                while not answer and time.perf_counter() < deadline:
                    QApplication.processEvents()
                    time.sleep(0.01)
                answers += answer
                QApplication.processEvents()
                time.sleep(0.01)
        marks = wait_for_js_condition(editor.web, "({click: __m.click, longest: __m.longest})", timeout=15.0)
        playing = [at for at, state in answers if state == "playing"]
        later = [at for at, state in answers if state != "playing" and playing and at > playing[0]]
        out["from 70%: times the test sees 'playing'"].append(len(playing))
        out["from 70%: click to the first answer"].append(answers[0][0] - marks["click"] if answers else 1500)
        if later:
            out["from 70%: click to the end of playback"].append(later[0] - marks["click"])
        out["from 70%: longest pause of the page"].append(marks["longest"])
        out["from 70%: longest pause of Anki"].append(process.longest * 1000)
        editor.set_note(None)
        parent.close()

    try:
        for _ in range(4):
            from_70_percent()
            without_graph()
    finally:
        Path(os.environ["AQE_MEASURE_OUT"]).write_text(json.dumps(out), encoding="utf-8")
