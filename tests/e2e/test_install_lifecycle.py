"""Suite #10 (SPEC §8.4): Anki updates and deletes the add-on while it is in use. The whole e2e session runs on
the files a release has (conftest's anki_base): that is the fresh install. The engine: test_engine_install.py."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.conftest import ADDON_DIR, ADDON_NUMERIC_ID, engine_binary, import_runtime_addon_module, release
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import basic_audio_note, click_and_wait_for_new_file, open_editor


def in_use(folder: Path) -> list[str]:
    """Files of ``folder`` that are open here, and programs that run from it: Windows would delete none."""
    if sys.platform == "win32":
        return [str(path) for path in folder.rglob("*") if path.is_file() and _locked(path)]
    if sys.platform == "darwin":
        told = subprocess.run(["lsof", "-Fn", "+D", str(folder)], capture_output=True, text=True).stdout
        return [line[1:] for line in told.splitlines() if line.startswith("n")]
    links = [*Path("/proc/self/fd").iterdir(), *Path("/proc").glob("[0-9]*/exe")]
    found = []
    for link in links:
        try:
            target = os.readlink(link)
        except OSError:
            continue
        if target.startswith(f"{folder}{os.sep}"):
            found.append(target)
    return found


def _locked(path: Path) -> bool:
    try:
        with open(path, "r+b"):  # refused for a program that runs and for its DLLs
            pass
        os.rename(path, path)  # refused for a file that is open
    except PermissionError:
        return True
    return False


@pytest.fixture
def folder() -> Path:
    return Path(import_runtime_addon_module(".runtime").ADDON_DIR).resolve()


def test_an_update_replaces_the_add_on_and_keeps_what_is_the_users(anki_mw, folder, tmp_path, monkeypatch) -> None:
    from aqt.addons import InstallOk

    manager = anki_mw.addonManager
    clip = real_clip(anki_mw, name="update.ogg").name
    note = basic_audio_note(anki_mw, clip)
    media = Path(anki_mw.col.media.dir())
    config = {**manager.getConfig(ADDON_NUMERIC_ID), "speed_step": 1.35}
    manager.writeConfig(ADDON_NUMERIC_ID, config)
    editor, parent = open_editor(anki_mw, note)
    try:
        faster = click_and_wait_for_new_file(editor, note, media, "faster", clip)
        assert in_use(folder), "nothing was in use: this test would show nothing"
        # SQLite's journal is there only while it writes.
        files = (path for path in (folder / "user_files").rglob("*") if path.is_file())
        mine = {path for path in files if not path.name.endswith("-journal")}
        assert any(path.name == engine_binary().name for path in mine)
        (folder / "of_the_old_version.py").touch()

        files = release.addon_files() | {"web/editor-test.js": ADDON_DIR / "web" / "editor-test.js"}
        release.write_zip(tmp_path / "new.ankiaddon", {name: path.read_bytes() for name, path in files.items()})
        busy: list[str] = []

        def delete(_manager, module: str) -> None:
            assert Path(manager.addonsFolder(module)).resolve() == folder
            busy.extend(in_use(folder))
            shutil.rmtree(folder)  # Anki's own moves it to the user's trash

        monkeypatch.setattr(type(manager), "deleteAddon", delete)
        done = manager.install(str(tmp_path / "new.ankiaddon"), manifest={"package": ADDON_NUMERIC_ID})
        assert isinstance(done, InstallOk) and done.compatible
        assert busy == []
        assert not (folder / "of_the_old_version.py").exists()
        assert {path for path in mine if not path.exists()} == set()
        assert manager.getConfig(ADDON_NUMERIC_ID) == config

        # until Anki is restarted, the open editor goes on
        click_and_wait_for_new_file(editor, note, media, "faster", faster)
    finally:
        editor.set_note(None)
        parent.close()


def test_nothing_is_in_use_any_more_when_anki_deletes_it(anki_mw, folder) -> None:
    from aqt import gui_hooks

    clip = real_clip(anki_mw, name="delete.ogg").name
    note = basic_audio_note(anki_mw, clip)
    editor, parent = open_editor(anki_mw, note)
    try:
        click_and_wait_for_new_file(editor, note, Path(anki_mw.col.media.dir()), "faster", clip)
        gui_hooks.addons_dialog_will_delete_addons(None, ["another"])
        assert in_use(folder)
        gui_hooks.addons_dialog_will_delete_addons(None, ["another", ADDON_NUMERIC_ID])
        assert in_use(folder) == []
    finally:
        editor.set_note(None)
        parent.close()
