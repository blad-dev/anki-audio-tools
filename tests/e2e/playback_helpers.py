"""Playback helpers (F-PLY-01..03): the page's state through __snappyTest, and a probe of real <audio> calls."""

from __future__ import annotations

import json

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.helpers import run_js, trusted_pointer_to_selector, wait_for_js_condition


def configure(anki_mw, **overrides: object) -> None:
    """Change config keys for this test; the harness restores the defaults before the next one."""
    manager = anki_mw.addonManager
    manager.writeConfig(ADDON_NUMERIC_ID, {**(manager.getConfig(ADDON_NUMERIC_ID) or {}), **overrides})


def trusted_click(editor, selector: str) -> None:
    """A real Qt click: like a user's, it lets the webview play audio (PlaybackRequiresUserGesture)."""
    trusted_pointer_to_selector(editor.web, selector, click=True)


def playback_js(ord_: int = 0) -> str:
    return f"window.__snappyTest?.playback({ord_}) ?? null"


def wait_for_playback(editor, predicate, ord_: int = 0, timeout: float = 10.0):
    return wait_for_js_condition(
        editor.web, playback_js(ord_), lambda state: state is not None and predicate(state), timeout
    )


def set_repeat(editor, enabled: bool, ord_: int = 0) -> None:
    """Tick or untick Repeat in the field's Play menu, as a user does, and close the menu.

    The first menu of a page opens once editor-lazy.js has arrived (P12), so this waits for it.
    """
    root = f'.sae-controls[data-sae-ord="{ord_}"]'
    toggle = json.dumps(root + ' [data-sae-menu="play"]')
    repeat = json.dumps(root + " [data-sae-repeat]")
    run_js(editor.web, f"document.querySelector({toggle}).click()")
    wait_for_js_condition(editor.web, f"!!document.querySelector({repeat})", lambda found: found is True)
    run_js(
        editor.web,
        f"""
        (() => {{
          const repeat = document.querySelector({repeat});
          if (repeat.checked !== {json.dumps(enabled)}) repeat.click();
          document.querySelector({toggle}).click();
        }})()
        """,
    )
    wait_for_playback(editor, lambda state: state["repeat"] is enabled, ord_)


def install_audio_probe(editor, ord_: int = 0) -> None:
    """Count play() calls on the field's real <audio> element (the original's real-audio probe)."""
    run_js(
        editor.web,
        f"""
        (() => {{
          const probe = window.__saeAudioProbe ??= {{ playCalls: 0 }};
          if (probe.installed) return;
          probe.installed = true;
          const play = HTMLMediaElement.prototype.play;
          HTMLMediaElement.prototype.play = function () {{
            if (this.closest('.sae-controls[data-sae-ord="{ord_}"]')) probe.playCalls += 1;
            return play.call(this);
          }};
        }})()
        """,
    )


def audio_probe_js(ord_: int = 0) -> str:
    return f"""
        (() => {{
          const audio = window.__snappyTest?.audio({ord_});
          const state = window.__snappyTest?.playback({ord_});
          return audio && state ? {{
            state,
            playCalls: window.__saeAudioProbe?.playCalls ?? 0,
            paused: audio.paused,
            loop: audio.loop,
            currentTimeMs: Math.round(audio.currentTime * 1000),
            durationMs: Math.round(audio.duration * 1000),
            errorCode: audio.error ? audio.error.code : null,
            readyState: audio.readyState,
            status: document.querySelector('.sae-status')?.textContent,
            busy: document.querySelector('.sae-controls')?.dataset.busy ?? null,
            note: window.__snappy?.note,
          }} : null;
        }})()
    """


def stop_audio(editor, ord_: int = 0) -> None:
    """Pause through the Play button, so no audio outlives the test."""
    run_js(
        editor.web,
        f"""
        (() => {{
          if (window.__snappyTest?.playback({ord_})?.state === "playing") {{
            document.querySelector('.sae-controls[data-sae-ord="{ord_}"] [data-sae-command="play"]')?.click();
          }}
          window.__snappyTest?.audio({ord_})?.pause();
        }})()
        """,
    )
