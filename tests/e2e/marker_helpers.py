"""Practice markers (F-CHO): a 2 s clip of real speech with its graph, Back and Forward, and repeated passes.

The clip is as long as the tone in the original's scenarios: its default markers lie at 0, 500, 1000 and 1500 ms.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, open_real_graph_editor, wait_for_graph
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.playback_helpers import trusted_click, wait_for_playback

MARKERS = [0, 500, 1000, 1500]
STRIP = '[data-testid="sae-marker-strip-0"]'


def open_marker_editor(anki_mw, name: str, **config: object):
    """An editor on the clip with its graph drawn: (editor, parent)."""
    source = Path(anki_mw.col.media.dir()) / name
    ffmpeg_convert(SPEECH, source, "-af", "asetpts=N/SR/TB,atrim=end=2")
    editor, parent, _track = open_real_graph_editor(anki_mw, source, **config)
    return editor, parent


def click_marker(editor, ratio: float, *, expected_count: int) -> list[int]:
    """Press the strip at ``ratio`` of the plot's drawn width; the markers it then has."""
    run_js(
        editor.web,
        f"""
        (() => {{
          const strip = document.querySelector({json.dumps(STRIP)}), rect = strip.getBoundingClientRect();
          const clientX = rect.left + rect.width * {ratio}, clientY = rect.top + 8;
          const at = {{ bubbles: true, cancelable: true, clientX, clientY }};
          strip.dispatchEvent(new PointerEvent('pointerdown', at));
          window.dispatchEvent(new PointerEvent('pointerup', at));
        }})()
        """,
    )
    return wait_for_graph(editor, lambda state: len(state["markersMs"]) == expected_count)["markersMs"]


def step(editor, name: str, start_ms: int, end_ms: int = 2000) -> dict:
    """Click Back or Forward; the graph once the selection runs from ``start_ms`` to ``end_ms``."""
    trusted_click(editor, button_selector(f"chorusing-{name}"))
    return wait_for_selection(editor, start_ms, end_ms)


def wait_for_selection(editor, start_ms: float, end_ms: float) -> dict:
    return wait_for_graph(
        editor,
        lambda s: (
            s["selection"] is not None
            and abs(s["selection"]["startMs"] - start_ms) <= 8
            and abs(s["selection"]["endMs"] - end_ms) <= 8
        ),
    )


# What the audio element did since Play, for a pass that does not start again.
_LOG = """
(() => {
  const audio = window.__snappyTest.audio(0);
  if (!audio) return;
  if (!window.__saeAudioLog) {
    const say = (what) => {
      const state = `${audio.paused ? ' paused' : ''}${audio.seeking ? ' seeking' : ''} ready ${audio.readyState}`;
      window.__saeAudioLog.push(`${Math.round(performance.now())} ${what} at ${audio.currentTime.toFixed(3)}${state}`);
    };
    for (const name of ['loadstart', 'emptied', 'loadedmetadata', 'canplay', 'play', 'playing', 'pause', 'seeked',
                        'ended', 'waiting', 'stalled', 'error'])
      audio.addEventListener(name, () => say(name));
    for (const name of ['play', 'pause', 'load']) {
      const original = audio[name].bind(audio);
      audio[name] = () => {
        say(`${name}()`);
        const result = original();
        result?.catch((error) => say(`refused: ${error.name}`));
        return result;
      };
    }
  }
  window.__saeAudioLog = [];
})()
"""


def play(editor) -> None:
    run_js(editor.web, _LOG)
    trusted_click(editor, button_selector("play"))
    wait_for_playback(editor, lambda state: state["state"] == "playing")


def set_auto_advance(editor, repeats: int, *, close: bool = True) -> None:
    """Turn Repeat and Auto-advance on in the field's Play menu, as a user does."""
    root = '.sae-controls[data-sae-ord="0"]'
    control = f"{root} [data-testid=sae-split-0-play-"
    run_js(
        editor.web,
        f"document.querySelector('{control}repeat]') || document.querySelector('{root} [data-sae-menu=play]').click()",
    )
    done = wait_for_js_condition(
        editor.web,
        f"""
        (() => {{
          const part = (name) => document.querySelector(`{control}${{name}}]`);
          if (!part('auto-advance')) return null;
          for (const name of ['repeat', 'auto-advance']) if (!part(name).checked) part(name).click();
          const count = part('auto-advance-repeats');
          count.value = '{repeats}';
          count.dispatchEvent(new Event('input', {{ bubbles: true }}));
          return [part('repeat').checked, part('auto-advance').checked, count.disabled];
        }})()
        """,
        lambda value: value is not None,
    )
    assert done == [True, True, False]
    if close:
        run_js(editor.web, f"document.querySelector('{root} [data-sae-menu=play]').click()")


def end_pass(editor, start_ms: int) -> dict:
    """The audio jumps to the end of the pass; the graph once the next pass plays from ``start_ms``."""
    wait_for_playback(editor, lambda state: state["state"] == "playing")
    run_js(
        editor.web,
        """
        (() => {
          const audio = window.__snappyTest.audio(0), end = window.__snappyTest.graph(0).selection.endMs;
          audio.currentTime = end / 1000;
          audio.dispatchEvent(new Event('ended'));
        })()
        """,
    )
    return wait_for_js_condition(
        editor.web,
        """
        (() => {
          const page = window.__snappyTest;
          return { audio: window.__saeAudioLog, ...page.graph(0), playing: page.playing(0),
                   atMs: page.audio(0).currentTime * 1000,
                   state: page.playback(0), readyState: page.audio(0).readyState,
                   status: document.querySelector('.sae-status').textContent };
        })()
        """,
        lambda s: s["playing"] and start_ms - 5 <= s["atMs"] < start_ms + 450 and s["selection"]["startMs"] == start_ms,
        timeout=5.0,
    )
