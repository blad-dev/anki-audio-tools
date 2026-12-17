"""Trace subprocesses and timings of one card switch, graph, edit and play. Copied into e2e/ and run as a test."""

import json
import os
import subprocess
import threading
import time
from pathlib import Path

import aqt

from e2e.editor_graph_helpers import _graph_state_js
from e2e.editor_note_helpers import _basic_audio_note, _button_selector, _configure_ffmpeg, _open_editor, _sound_filename, _wait_for_generated_mp3
from e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition

OUT = Path(os.environ["AQE_MEASURE_OUT"])
EVENTS = []
T0 = [time.perf_counter()]


def mark(label):
    EVENTS.append((round((time.perf_counter() - T0[0]) * 1000), "MARK", label))


_orig_init = subprocess.Popen.__init__
_orig_wait = subprocess.Popen.wait


def _init(self, args, *a, **kw):
    self._aqe_start = time.perf_counter()
    self._aqe_name = Path(str(args[0] if isinstance(args, (list, tuple)) else args).split()[0]).name
    self._aqe_args = " ".join(str(x) for x in args)[:300] if isinstance(args, (list, tuple)) else str(args)[:300]
    return _orig_init(self, args, *a, **kw)


def _wait(self, *a, **kw):
    result = _orig_wait(self, *a, **kw)
    if not getattr(self, "_aqe_logged", False) and self.returncode is not None:
        self._aqe_logged = True
        EVENTS.append((round((self._aqe_start - T0[0]) * 1000), f"PROC {round((time.perf_counter() - self._aqe_start) * 1000)}ms "
                       f"[{threading.current_thread().name}]", self._aqe_args))
    return result


def test_trace(anki_mw, ffmpeg_config):
    media = Path(anki_mw.col.media.dir())
    generate_tone(ffmpeg_config, media / "trace.mp3", duration_s=3)
    note = _basic_audio_note(anki_mw, "trace.mp3")
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=False)
    subprocess.Popen.__init__ = _init
    subprocess.Popen.wait = _wait
    try:
        T0[0] = time.perf_counter()
        mark("open editor")
        editor, parent = _open_editor(anki_mw, note)
        wait_for_condition(lambda: True, timeout=0.1)
        click_selector(editor.web, '[data-testid="aqe-button-0-graph"]', timeout=10)
        mark("controls ready, graph clicked")
        wait_for_js_condition(editor.web, _graph_state_js(), lambda s: bool(s) and (s.get("durationMs") or 0) > 0, timeout=30)
        mark("graph shown")
        end = time.perf_counter() + 1.5
        wait_for_condition(lambda: time.perf_counter() > end, timeout=5)
        mark("click faster")
        previous = _sound_filename(note.fields[0])
        click_selector(editor.web, _button_selector("aqe:faster"), timeout=10)
        _wait_for_generated_mp3(note, media, previous)
        mark("field updated")
        end = time.perf_counter() + 2
        wait_for_condition(lambda: time.perf_counter() > end, timeout=5)
        mark("click play")
        click_selector(editor.web, _button_selector("aqe:play"), timeout=10)
        end = time.perf_counter() + 2
        wait_for_condition(lambda: time.perf_counter() > end, timeout=5)
        mark("end")
        editor.set_note(None)
        parent.close()
    finally:
        subprocess.Popen.__init__ = _orig_init
        subprocess.Popen.wait = _orig_wait
        OUT.write_text(json.dumps(sorted(EVENTS), indent=0), encoding="utf-8")
