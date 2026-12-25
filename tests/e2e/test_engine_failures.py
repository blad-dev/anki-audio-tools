"""Suite #5 (SPEC §8.4): the engine fails while the user edits. The note stays as it was, the editor says why, and the
next click works. (A crash loop, a hang and another protocol: unit/test_engine_client.py; a full disk: the engine's
stdio.rs; a missing or damaged download: test_engine_install.py.)"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    status_js,
)
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition


@pytest.mark.parametrize("command", ["denoise", "faster"])
def test_an_engine_killed_during_an_edit_leaves_the_note_and_the_next_click_works(
    anki_mw, monkeypatch, command: str
) -> None:
    source = real_mp3(anki_mw, f"editor_engine_killed_{command}.mp3")
    media_dir = Path(anki_mw.col.media.dir())
    note = basic_audio_note(anki_mw, source.name)
    field = note.fields[0]
    client = import_runtime_addon_module(".runtime").client()
    request = client.request
    killed: list[int] = []

    def request_and_kill(method: str, params: dict[str, Any], **kwargs: Any) -> int:
        number = request(method, params, **kwargs)
        if method == "render" and not killed:
            killed.append(client.process.pid)
            client.process.kill()
        return number

    editor, parent = open_editor(anki_mw, note)
    try:
        monkeypatch.setattr(client, "request", request_and_kill)
        click_selector(editor.web, button_selector(command), timeout=10.0)
        wait_for_js_condition(
            editor.web, status_js(), lambda text: "The audio engine stopped unexpectedly." in (text or ""), timeout=10.0
        )
        assert killed
        assert note.fields[0] == field
        assert not list(media_dir.glob(f"{source.stem}__aqe_*"))
        made = import_runtime_addon_module(".runtime").output_dir()
        assert not list(made.glob(f"{source.stem}__aqe_*")), "the engine's half-made file stays"
        wait_for_condition(lambda: client.state == "ready", timeout=10.0, message="the engine did not come back")
        assert client.process.pid != killed[0]
        click_and_wait_for_new_file(editor, note, media_dir, "faster", source.name)
    finally:
        editor.set_note(None)
        parent.close()
