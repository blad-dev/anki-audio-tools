"""An engine that does not run: each click says so, and the toolbar stays usable (F-RUN-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_single_controls
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure

STATUS = "document.querySelector('.sae-status').textContent"


def test_what_runs_on_the_main_thread_runs_after_the_caller(anki_mw) -> None:
    """Anki's own run_on_main runs it at once there: an answer came before the request had returned its number."""
    ran: list[int] = []
    import_runtime_addon_module(".runtime").run_on_main(lambda: ran.append(1))
    assert ran == []
    wait_for_condition(lambda: ran == [1], timeout=5.0)


@pytest.mark.parametrize("command", ["volume-up", "graph"])
def test_a_click_without_an_engine_fails_each_time(anki_mw, monkeypatch, command: str) -> None:
    name = "engine_failure.wav"
    generate_tone(Path(anki_mw.col.media.dir()) / name, 0.5)
    configure(anki_mw)
    client = import_runtime_addon_module(".runtime").client()
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, name))
    try:
        wait_for_single_controls(editor, name)
        session = import_runtime_addon_module(".editor_session").session_of(editor)
        for told in ("gone", "gone again"):
            gone = {"error": {"code": "AQE-RUNTIME-005", "message": f"The engine is {told}."}}
            monkeypatch.setattr(client, "_failure_for_state", lambda gone=gone: gone)
            click_selector(editor.web, button_selector(command), timeout=5.0)
            wait_for_js_condition(editor.web, STATUS, lambda text, told=told: f"{told}." in (text or ""), 5.0)
            assert session.requests == {}
    finally:
        editor.set_note(None)
        parent.close()
