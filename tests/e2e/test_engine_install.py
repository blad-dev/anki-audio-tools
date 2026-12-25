"""The engine is not there yet: it is downloaded in the background while Anki goes on (F-RUN-01, SPEC §7)."""

from __future__ import annotations

import functools
import hashlib
import http.server
import importlib
import json
import threading
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from PyQt6.QtTest import QTest

from tests.e2e.conftest import engine_binary, engine_files, import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    click_and_wait_for_new_file,
    open_editor,
    status_js,
)
from tests.e2e.graph_helpers import wait_for_track
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.e2e.test_settings_dialog_diagnostics import TAB, wait_for_text


class Release(http.server.SimpleHTTPRequestHandler):
    """The folder the pack is in; its files come once ``open`` is set."""

    open = threading.Event()

    def do_GET(self) -> None:
        self.open.wait(30)
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def no_engine(anki_mw, tmp_path, monkeypatch):
    """No engine is installed, and the pack waits on a server: (where it goes, the pack)."""
    runtime = import_runtime_addon_module(".runtime")
    release = tmp_path / "release"
    release.mkdir()
    pack = release / "engine.zip"
    files = {path.name: path.read_bytes() for path in engine_files()}
    with zipfile.ZipFile(pack, "w") as made:
        for name, data in files.items():
            made.writestr(name, data)
        sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        made.writestr("manifest.json", json.dumps({"files": sums}))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Release, directory=str(release)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    entry = {
        "url": f"http://127.0.0.1:{server.server_port}/engine.zip",
        "size": pack.stat().st_size,
        "sha256": hashlib.sha256(pack.read_bytes()).hexdigest(),
    }
    lock = runtime.ADDON_DIR / "engine.lock.json"
    before = lock.read_text(encoding="utf-8")
    lock.write_text(json.dumps({"version": runtime.ENGINE_VERSION, "packs": {runtime.target(): entry}}))
    binary = tmp_path / "engine" / "2-x" / engine_binary().name
    installed, setup = runtime._client, runtime._engine_setup
    monkeypatch.setattr(runtime, "engine_path", lambda: binary)
    runtime._client = runtime._engine_setup = None
    Release.open.clear()
    yield binary, pack
    Release.open.set()
    runtime._engine_setup.close()
    runtime.client().stop()
    runtime._client, runtime._engine_setup = installed, setup
    lock.write_text(before, encoding="utf-8")
    server.shutdown()


def test_the_editor_waits_for_the_download_and_works_after_it(anki_mw, no_engine) -> None:
    runtime = import_runtime_addon_module(".runtime")
    binary, _pack = no_engine
    clip = real_clip(anki_mw, name="waits.ogg").name
    note = basic_audio_note(anki_mw, clip)
    runtime._start_engine()
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Downloading audio engine… 0%")
        off = f"document.querySelector('{button_selector('faster')}').disabled"
        play = f"document.querySelector('{button_selector('play')}').disabled"
        wait_for_js_condition(editor.web, f"[{off}, {play}]", lambda found: found == [True, False])
        assert not binary.exists()

        Release.open.set()
        wait_for_js_condition(editor.web, off, lambda found: found is False, timeout=30.0)
        click_and_wait_for_new_file(editor, note, Path(anki_mw.col.media.dir()), "faster", clip)
        wait_for_condition(lambda: [path.name for path in binary.parents[1].iterdir()] == ["2-x"], timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()


def test_the_graph_comes_by_itself_once_the_engine_is_there(anki_mw, no_engine) -> None:
    runtime = import_runtime_addon_module(".runtime")
    configure(anki_mw, show_graph_by_default=True)
    note = basic_audio_note(anki_mw, real_clip(anki_mw, name="draws_later.ogg").name)
    runtime._start_engine()
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Downloading audio engine… 0%")
        QTest.qWait(300)  # longer than the page waits before it asks for a graph
        seen = f"[document.querySelectorAll('.sae-graph').length, {status_js()}]"
        wait_for_js_condition(editor.web, seen, lambda found: found == [0, "Downloading audio engine… 0%"])

        Release.open.set()
        assert wait_for_track(editor)["analyses"] == 1
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "")
    finally:
        editor.set_note(None)
        parent.close()


def test_diagnostics_installs_the_users_file_and_repairs(anki_mw, no_engine) -> None:
    from aqt.qt import QFileDialog

    runtime = import_runtime_addon_module(".runtime")
    binary, pack = no_engine
    runtime._start_engine()  # its download hangs: the file takes its place
    dialog = open_settings_dialog(anki_mw)
    try:
        click_selector(dialog, TAB, timeout=5.0)
        wait_for_text(dialog, "runtime-status", "Downloading audio engine… 0%")
        wrong = Path(pack).with_name("wrong.zip")
        wrong.write_bytes(b"x")
        for chosen, answer in ((wrong, "This file is not the audio engine"), (pack, "The audio engine is installed.")):
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(chosen), "")):
                click_selector(dialog, '[data-testid="install-engine"]', timeout=5.0)
                wait_for_text(dialog, "diagnostics-message", answer, timeout=40.0)
        wait_for_text(dialog, "runtime-status", "Ready")

        Release.open.set()
        click_selector(dialog, '[data-testid="repair-engine"]', timeout=5.0)
        wait_for_text(dialog, "diagnostics-message", "no damaged files", timeout=20.0)
        with binary.with_name("manifest.json").open("a") as manifest:
            manifest.write(" broken")
        click_selector(dialog, '[data-testid="repair-engine"]', timeout=5.0)
        wait_for_text(dialog, "diagnostics-message", "The audio engine is installed.", timeout=40.0)
        wait_for_text(dialog, "runtime-status", "Ready")
    finally:
        dialog.close()


def test_the_next_profile_goes_on_with_the_download(anki_mw, monkeypatch) -> None:
    """Closing a profile ends the engine's download; opening one is all that happens until Anki starts again."""
    runtime = import_runtime_addon_module(".runtime")
    started: list[bool] = []
    monkeypatch.setattr(runtime, "_start_engine", lambda: started.append(True))
    monkeypatch.setattr(runtime, "_closed", False)
    gui_hooks = importlib.import_module("aqt.gui_hooks")
    assert any(callback.__name__ == "_on_profile_did_open" for callback in gui_hooks.profile_did_open._hooks)
    runtime.on_profile_did_open()  # the first one: Anki's start does it
    monkeypatch.setattr(runtime, "_closed", True)
    runtime.on_profile_did_open()
    wait_for_condition(lambda: bool(started), message="the engine")
    assert started == [True]


def test_the_folder_for_new_files_goes_when_anki_closes(anki_mw) -> None:
    runtime = import_runtime_addon_module(".runtime")
    folder = runtime.output_dir()
    (folder / "held.mp3").write_bytes(b"left behind")
    runtime.remove_output_dir()  # shutdown() ends with it
    assert not folder.exists()
    assert runtime.output_dir().is_dir() and runtime.output_dir() != folder  # another profile was opened
