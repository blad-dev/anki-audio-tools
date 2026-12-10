"""Measure how long the editor takes to load and to switch cards.

run_focus.py copies this file into e2e/ of both versions, where it runs as a test.
Writes one JSON object to the file named in AQE_MEASURE_OUT.
"""

import json
import os
import statistics
import time
from pathlib import Path

import aqt
from aqt import gui_hooks

from e2e.browser_workflow_helpers import add_basic_audio_note, close_browser
from e2e.editor_note_helpers import _configure_ffmpeg, _open_editor
from e2e.helpers import generate_tone, wait_for_condition

NOTES = 6
# Counts every pause of the page that is longer than 4 ms.
HEARTBEAT = """(() => {
  if (!window.__hb) {
    const channel = new MessageChannel();
    window.__hb = {last: performance.now(), gaps: [], on: false};
    channel.port1.onmessage = () => {
      const now = performance.now(), gap = now - __hb.last;
      if (__hb.on && gap > 4) __hb.gaps.push(gap);
      __hb.last = now;
      setTimeout(() => channel.port2.postMessage(0), 0);
    };
    channel.port2.postMessage(0);
  }
  __hb.gaps = []; __hb.on = true; return 1;
})()"""


def _settle(seconds):
    end = time.perf_counter() + seconds
    wait_for_condition(lambda: time.perf_counter() > end, timeout=seconds + 5, message="settle")


def _value(web, js):
    out = []
    web.evalWithCallback(js, out.append)
    wait_for_condition(lambda: bool(out), timeout=30, message=js)
    return out[0]


def test_measure(anki_mw, ffmpeg_config):
    media = Path(anki_mw.col.media.dir())
    notes = []
    for i in range(NOTES):
        generate_tone(ffmpeg_config, media / f"measure_{i}.mp3", duration_s=2)
        notes.append(add_basic_audio_note(anki_mw, (f"measure_{i}.mp3",)))
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=False)

    open_ms = []
    for i in range(8):
        start = time.perf_counter()
        editor, parent = _open_editor(anki_mw, notes[i % NOTES])
        wait_for_condition(
            lambda: _value(editor.web, "!!document.querySelector('.aqe-controls')") is True,
            timeout=30, message="controls",
        )
        open_ms.append((time.perf_counter() - start) * 1000)
        editor.set_note(None)
        parent.close()
        _settle(0.2)

    query = "nid:" + ",".join(str(note.id) for note in notes)
    browser = aqt.dialogs.open("Browser", anki_mw, search=(query,))
    browser.show()
    wait_for_condition(lambda: browser.isVisible() and browser.table.len() == NOTES, timeout=30, message="browser")
    web = browser.editor.web
    hooks = gui_hooks.editor_will_load_note
    ours = [
        hook for hook in list(hooks._hooks)
        if "on_editor_will_load_note" in str(getattr(hook, "__qualname__", "")) + str(getattr(hook, "__name__", ""))
    ]
    assert ours

    def switch_cards(count):
        rows = []
        for k in range(count):
            _value(web, HEARTBEAT)
            note = notes[k % NOTES]
            browser.table.select_single_card(note.card_ids()[0])
            wait_for_condition(
                lambda: browser.editor.note and browser.editor.note.id == note.id, timeout=30, message="selection"
            )
            _settle(0.6)
            rows.append(_value(web, "(() => { __hb.on = false; return __hb.gaps; })()"))
        return rows[3:]

    for hook in ours:
        hooks.remove(hook)
    without = switch_cards(13)
    for hook in ours:
        hooks.append(hook)
    with_addon = switch_cards(63)
    close_browser(browser)

    result = {
        "open first editor": open_ms[0],
        "open later editor": statistics.median(open_ms[1:]),
        "blocked per card, no add-on": statistics.median(sum(row) for row in without),
        "blocked per card": statistics.median(sum(row) for row in with_addon),
        "longest pause": max(max(row, default=0) for row in with_addon),
    }
    Path(os.environ["AQE_MEASURE_OUT"]).write_text(json.dumps(result), encoding="utf-8")
