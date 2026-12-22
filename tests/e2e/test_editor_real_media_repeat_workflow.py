"""Repeat with a real recording in the webview (F-PLY-02).

Ported from the original's e2e/test_editor_real_media_repeat_workflow.py. The original's graph
loaded the clip and gave its duration; these ports read the duration from the <audio> element, and the m4a port
loads the clip as a pointer over Play does.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tests.e2e.cursor_helpers import open_real_graph_editor, real_mp3, wait_for_graph
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_js_condition, wait_for_selector
from tests.e2e.playback_helpers import (
    audio_probe_js,
    configure,
    install_audio_probe,
    set_repeat,
    stop_audio,
    trusted_click,
)

MEDIA_FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "audio"
EXPECTED_FORVO_REPEAT_PLAY_CALLS = 3
MAX_FORVO_REPEAT_PLAY_CALLS = EXPECTED_FORVO_REPEAT_PLAY_CALLS + 1


def open_real_media_editor(anki_mw, fixture: Path, **config: object):
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / fixture.name
    shutil.copy2(fixture, source)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, **config)
    editor, parent = open_editor(anki_mw, note)
    wait_for_selector(editor.web, button_selector("play"), timeout=10.0)
    return media_dir, source, note, editor, parent


def wait_for_real_playback(editor):
    return wait_for_js_condition(
        editor.web,
        audio_probe_js(),
        lambda value: (
            value is not None
            and value["state"]["state"] == "playing"
            and value["paused"] is False
            and value["currentTimeMs"] > 0
        ),
        timeout=10.0,
    )


def _reached_expected_passes(value) -> bool:
    if value is None:
        return False
    if value["playCalls"] > MAX_FORVO_REPEAT_PLAY_CALLS:
        raise AssertionError(f"repeat exceeded the play-call budget: {value!r}")
    return (
        value["state"]["state"] == "playing"
        and value["state"]["repeat"] is True
        and value["paused"] is False
        and value["errorCode"] is None
        and value["playCalls"] >= EXPECTED_FORVO_REPEAT_PLAY_CALLS
    )


def test_real_media_repeat_keeps_audio_playing_after_repeated_full_file_loops(anki_mw) -> None:
    _media_dir, source, _note, editor, parent = open_real_media_editor(
        anki_mw, MEDIA_FIXTURE_DIR / "forvo_Vertrag.ogg", repeat_playback_by_default=False
    )
    try:
        set_repeat(editor, True)
        install_audio_probe(editor)
        trusted_click(editor, button_selector("play"))
        started = wait_for_real_playback(editor)

        repeated = wait_for_js_condition(
            editor.web,
            audio_probe_js(),
            _reached_expected_passes,
            timeout=(started["durationMs"] / 1000) * (EXPECTED_FORVO_REPEAT_PLAY_CALLS + 1) + 8.0,
        )

        assert repeated["loop"] is False
        assert EXPECTED_FORVO_REPEAT_PLAY_CALLS <= repeated["playCalls"] <= MAX_FORVO_REPEAT_PLAY_CALLS
        assert repeated["state"]["label"] == "Pause"
        assert source.name == "forvo_Vertrag.ogg"
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_real_m4a_reports_browser_audio_error_in_local_webview(anki_mw) -> None:
    _media_dir, source, _note, editor, parent = open_real_media_editor(
        anki_mw, MEDIA_FIXTURE_DIR / "59ee74246d5fa0664820df3d6f5fc8bfb4bf79dd.m4a", repeat_playback_by_default=False
    )
    try:
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
        trusted_pointer_to_selector(editor.web, button_selector("play"), click=False)
        failed = wait_for_js_condition(
            editor.web,
            "(() => { const r = window.__snappyTest?.readiness(0); const a = window.__snappyTest?.audio(0);"
            " return r && a ? { ...r, src: a.getAttribute('src'), readyState: a.readyState } : null; })()",
            lambda state: state is not None and state["state"] == "failed" and state["reason"] == "audio_error",
            timeout=10.0,
        )

        assert failed["src"] == source.name
        assert failed["readyState"] == 0
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_real_mp3_playback_advances_graph_cursor_without_test_driver(anki_mw) -> None:
    source = real_mp3(anki_mw)
    editor, parent, _track = open_real_graph_editor(anki_mw, source)
    try:
        trusted_click(editor, button_selector("play"))
        before = wait_for_graph(editor, lambda state: state["cursorVisible"])
        advanced = wait_for_graph(
            editor, lambda state: state["progressMs"] >= 180 and state["cursorX"] > before["plot"]["left"] + 20
        )
        probe = wait_for_js_condition(
            editor.web, audio_probe_js(), lambda value: value is not None and value["currentTimeMs"] >= 180, timeout=5.0
        )

        assert advanced["cursorMs"] == advanced["progressMs"]
        assert probe["state"]["state"] == "playing" or probe["currentTimeMs"] > 0
        assert probe["errorCode"] is None
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
