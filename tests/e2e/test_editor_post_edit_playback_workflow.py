"""Play after an edit (F-PLY-03).

Ported from the original's e2e/test_editor_post_edit_playback_workflow.py. The original's Python waited for a
"post-edit playback ready" event from the page before it started playback; v2 starts playback in the page when
the new file arrives. So the ready-event scenario delays that arrival instead and checks that the new file still
plays, and the rendered-graph scenario checks that a graph on show does not hold the new file's playback back.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.cursor_helpers import open_real_graph_editor, real_mp3
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, status_js, wait_for_generated_file
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_track
from tests.e2e.helpers import generate_tone, run_js, wait_for_js_condition, wait_for_selector
from tests.e2e.playback_helpers import audio_probe_js, stop_audio, trusted_click


def _wait_for_real_playback_of(editor, filename: str):
    return wait_for_js_condition(
        editor.web,
        audio_probe_js(),
        lambda value: (
            value is not None
            and value["state"]["src"] == filename
            and value["state"]["state"] == "playing"
            and value["paused"] is False
            and value["currentTimeMs"] > 50
        ),
        timeout=6.0,
    )


def test_standard_edit_plays_new_generated_audio(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_post_edit_playback_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster"), timeout=10.0)
        trusted_click(editor, button_selector("faster"))
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        playing = _wait_for_real_playback_of(editor, generated_name)

        assert playing["state"]["label"] == "Pause"
        assert playing["errorCode"] is None
        assert generated_name != source.name
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_post_edit_playback_waits_for_frontend_ready_event(anki_mw) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_post_edit_playback_retry_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector("faster"), timeout=10.0)
        run_js(
            editor.web,
            """
            (() => {
              const runtime = window.__snappy;
              const receive = runtime.receive.bind(runtime);
              runtime.receive = (event) => {
                if (event.type !== "field") return receive(event);
                runtime.receive = receive;
                setTimeout(() => receive(event), 1500);
              };
            })()
            """,
        )
        trusted_click(editor, button_selector("faster"))
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        playing = _wait_for_real_playback_of(editor, generated_name)

        assert playing["state"]["label"] == "Pause"
        assert playing["errorCode"] is None
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def _install_post_edit_loading_audio_driver(editor) -> None:
    """Hold every field <audio> before its metadata until released, and count play() calls instead of playing."""
    run_js(
        editor.web,
        """
        (() => {
          window.__saePostEditLoadingPlayCount = 0;
          window.__saePostEditMetadataReleased = false;
          const markReady = (audio) => {
            Object.defineProperty(audio, "readyState", { configurable: true, value: 4 });
            audio.dispatchEvent(new Event("loadedmetadata"));
          };
          const install = (audio) => {
            if (audio.__saeLoadingDriver) return;
            audio.__saeLoadingDriver = true;
            Object.defineProperty(audio, "readyState", { configurable: true, get: () => 0 });
            audio.addEventListener("loadedmetadata", (event) => {
              if (!window.__saePostEditMetadataReleased) event.stopImmediatePropagation();
            }, true);
            audio.pause = () => undefined;
            audio.play = () => {
              window.__saePostEditLoadingPlayCount += 1;
              return Promise.resolve();
            };
          };
          const installAll = () => document.querySelectorAll(".sae-controls audio").forEach(install);
          new MutationObserver(installAll).observe(document.body, { childList: true, subtree: true });
          window.__saeReleasePostEditMetadata = () => {
            window.__saePostEditMetadataReleased = true;
            document.querySelectorAll(".sae-controls audio").forEach(markReady);
          };
          installAll();
        })()
        """,
    )


LOADING_JS = """
(() => ({
  playCount: window.__saePostEditLoadingPlayCount || 0,
  readiness: window.__snappyTest?.readiness(0)?.state ?? "",
  playback: window.__snappyTest?.playback(0) ?? null,
  src: window.__snappyTest?.audio(0)?.getAttribute("src") || "",
  statusKind: document.querySelector('.sae-controls[data-sae-ord="0"] .sae-status')?.dataset.kind ?? "",
}))()
"""


@pytest.mark.parametrize(
    ("command", "source_stem", "expected_status"),
    [("faster", "speed", "Increased speed to x1.5."), ("volume-up", "volume", "Increased volume by 15 dB.")],
)
def test_standard_edit_waits_for_generated_audio_metadata_before_html_playback(
    anki_mw, command: str, source_stem: str, expected_status: str
) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"editor_post_edit_playback_loading_{source_stem}_source.wav"
    generate_tone(source, 1.0)
    note = basic_audio_note(anki_mw, source.name)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_selector(editor.web, button_selector(command), timeout=10.0)
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        _install_post_edit_loading_audio_driver(editor)
        trusted_click(editor, button_selector(command))
        generated_name = wait_for_generated_file(note, media_dir, source.name)
        loading = wait_for_js_condition(
            editor.web,
            LOADING_JS,
            lambda value: (
                value["playback"] is not None
                and value["playback"]["src"] == generated_name
                and value["readiness"] == "loading_metadata"
                and value["playCount"] == 0
            ),
            timeout=7.0,
        )
        assert loading["playback"]["state"] == "playing"
        wait_for_js_condition(editor.web, status_js(), lambda text: text == expected_status, timeout=5.0)
        run_js(editor.web, "window.__saeReleasePostEditMetadata()")
        playing = wait_for_js_condition(
            editor.web, LOADING_JS, lambda value: value["playCount"] == 1 and value["readiness"] == "ready", timeout=5.0
        )

        assert playing["playback"]["state"] == "playing"
        assert playing["playback"]["label"] == "Pause"
        assert playing["src"] == generated_name.replace(" ", "%20")
        assert playing["statusKind"] != "error"
    finally:
        editor.set_note(None)
        parent.close()


def test_post_edit_playback_ready_uses_the_rendered_graph_when_one_is_already_visible(anki_mw) -> None:
    source = real_mp3(anki_mw, "editor_post_edit_rendered_graph.mp3")
    editor, parent, track = open_real_graph_editor(anki_mw, source)
    try:
        trusted_click(editor, button_selector("faster"))
        generated_name = wait_for_generated_file(editor.note, source.parent, source.name)
        _wait_for_real_playback_of(editor, generated_name)
        redrawn = wait_for_track(editor, lambda state: state["sourceFilename"] == generated_name)
        assert redrawn["durationMs"] < track["durationMs"]
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
