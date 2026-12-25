"""The graph's analysis ahead of the click (P5; owner, 2026-12-20): short clips, once a note stays shown. New in v2."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtTest import QTest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_single_controls
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition
from tests.e2e.playback_helpers import configure

_DWELL_MS = 300


class Requests:
    """The engine requests the add-on sent, as (method, lane, file name), and the analyses that came back."""

    def __init__(self, monkeypatch) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.cached: list[tuple[str, bool]] = []  # (lane, from the engine's cache)
        client = import_runtime_addon_module(".runtime").client()
        request = client.request

        def recorded(method: str, params: dict[str, Any], *, lane="interactive", on_reply=None, **kwargs: Any) -> int:
            self.sent.append((method, lane, Path(params.get("path", "")).name))

            def replied(reply: dict[str, Any]) -> dict[str, Any]:
                if method == "analyze" and "ok" in reply:
                    self.cached.append((lane, reply["ok"]["cached"]))
                return on_reply(reply) if on_reply is not None else reply

            return request(method, params, lane=lane, on_reply=replied, **kwargs)

        monkeypatch.setattr(client, "request", recorded)

    def wait_for_background_analyses(self, count: int) -> None:
        wait_for_condition(
            lambda: sum(lane == "background" for lane, _ in self.cached) >= count,
            timeout=10.0,
            message=f"background analyses: {self.sent}",
        )


def _notes(anki_mw, prefix: str, count: int, seconds: float = 0.6) -> tuple[list[str], list[Any]]:
    media_dir = Path(anki_mw.col.media.dir())
    names = [f"editor_prefetch_{prefix}_{index}.wav" for index in range(count)]
    for name in names:
        generate_tone(media_dir / name, seconds)
    return names, [basic_audio_note(anki_mw, name) for name in names]


def test_a_shown_clip_is_analyzed_once_and_the_click_takes_that_result(anki_mw, monkeypatch) -> None:
    names, notes = _notes(anki_mw, "shown", 1)
    requests = Requests(monkeypatch)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        requests.wait_for_background_analyses(1)
        QTest.qWait(_DWELL_MS * 2)
        assert requests.sent == [("probe", "background", names[0]), ("analyze", "background", names[0])]
        click_graph_and_wait(editor, lambda state: state["sourceFilename"] == names[0])
        assert requests.cached == [("background", False), ("interactive", True)]
    finally:
        editor.set_note(None)
        parent.close()


def test_switching_notes_faster_than_the_dwell_analyzes_only_the_last(anki_mw, monkeypatch) -> None:
    names, notes = _notes(anki_mw, "switch", 6)
    requests = Requests(monkeypatch)
    editor, parent = open_editor(anki_mw, notes[0])
    stayed = set()  # a busy computer can take longer over a step than the dwell: then the note did stay shown
    try:
        for name, note in zip(names[1:], notes[1:], strict=True):
            since = time.monotonic()
            editor.set_note(note, hide=False, focusTo=0)
            QTest.qWait(50)
            if time.monotonic() - since >= _DWELL_MS / 1000:
                stayed.add(name)
        requests.wait_for_background_analyses(1)
        QTest.qWait(_DWELL_MS * 2)
        assert {names[-1]} <= {name for _, _, name in requests.sent} <= {names[-1], *stayed}
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("case", ["long clip", "no Graph button", "closed"])
def test_no_analysis_ahead_of_the_click(anki_mw, monkeypatch, case: str) -> None:
    names, notes = _notes(anki_mw, case.replace(" ", "_"), 1, 10.5 if case == "long clip" else 0.6)
    if case == "no Graph button":
        configure(anki_mw, visible_editor_buttons=["aqe:play"])
    requests = Requests(monkeypatch)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        if case == "closed":
            editor.set_note(None)
        else:
            wait_for_single_controls(editor, names[0])
        QTest.qWait(_DWELL_MS * 3)
        assert requests.sent == ([("probe", "background", names[0])] if case == "long clip" else [])
    finally:
        editor.set_note(None)
        parent.close()


def test_an_edited_file_is_analyzed_too(anki_mw, monkeypatch) -> None:
    names, notes = _notes(anki_mw, "edited", 1)
    requests = Requests(monkeypatch)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        requests.wait_for_background_analyses(1)
        click_selector(editor.web, button_selector("faster"), timeout=5.0)
        requests.wait_for_background_analyses(2)
        analyzed = [name for method, _, name in requests.sent if method == "analyze"]
        assert analyzed[0] == names[0]
        assert f"[sound:{analyzed[1]}]" in editor.note.fields[0]
        assert analyzed[1] != names[0]
    finally:
        editor.set_note(None)
        parent.close()
