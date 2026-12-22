"""Engine work that finishes after the editor closed (F-UX-04).

Ported from e2e/test_editor_closed_during_work_workflow.py of the original's linux-support branch. The seam is the
engine client, as in race_helpers.py: the analysis' reply waits on the reader thread until the editor is gone.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.helpers import wait_for_condition
from tests.e2e.playback_helpers import configure


@pytest.mark.parametrize("fails", [False, True], ids=["finished", "failed"])
def test_default_graph_result_is_ignored_after_the_editor_closed(anki_mw, monkeypatch, fails: bool) -> None:
    source = real_mp3(anki_mw, f"editor_closed_during_graph_{fails}.mp3")
    configure(anki_mw, show_graph_by_default=True)
    client = import_runtime_addon_module(".runtime").client()
    request = client.request
    arrived, release = threading.Event(), threading.Event()
    delivered: list[object] = []

    def held_request(method: str, params: dict[str, Any], *, callback=None, on_reply=None, **kwargs: Any) -> int:
        if method != "analyze" or callback is None or kwargs.get("lane") == "background":
            return request(method, params, callback=callback, on_reply=on_reply, **kwargs)

        def hold(reply: dict[str, Any]) -> dict[str, Any]:
            arrived.set()
            assert release.wait(20)
            if fails:
                reply = {"error": {"code": "AQE-GRAPH-001", "message": "analysis failed after close"}}
            return on_reply(reply) if on_reply is not None else reply

        def observed(reply: dict[str, Any]) -> None:
            try:
                callback(reply)
            except Exception as exc:
                delivered.append(exc)
                raise
            delivered.append(None)

        return request(method, params, callback=observed, on_reply=hold, **kwargs)

    monkeypatch.setattr(client, "request", held_request)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_condition(arrived.is_set, timeout=20.0, message="the graph was not analyzed")
        editor.cleanup()
        assert editor.web is None
        release.set()
        wait_for_condition(lambda: bool(delivered), timeout=20.0, message="the late result was not delivered")
        assert delivered == [None]
    finally:
        release.set()
        parent.close()
