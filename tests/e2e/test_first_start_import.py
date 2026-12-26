"""The original add-on beside this one (D14), and this one twice (SPEC C50, C51)."""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.helpers import _run_event_loop_step, click_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure

FOLDER = "1234567890"
SECOND = "snappy_audio_editor"


def boxes() -> list[QMessageBox]:
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]


def answer(text: str, button: QMessageBox.StandardButton) -> None:
    wait_for_condition(lambda: any(text in box.text() for box in boxes()), timeout=10.0, message=f"no question: {text}")
    box = next(box for box in boxes() if text in box.text())
    box.button(button).click()


@pytest.fixture
def original(anki_mw) -> Iterator[Path]:
    """An installed original, as from AnkiWeb, with settings of its user's."""
    folder = Path(anki_mw.addonManager.addonsFolder(FOLDER))
    folder.mkdir()
    (folder / "__init__.py").touch()
    (folder / "manifest.json").write_text('{"package": "anki_audio_quick_editor"}', encoding="utf-8")
    shipped = {"_config_version": 2, "repeat_playback_by_default": True, "show_graph_by_default": False}
    (folder / "config.json").write_text(json.dumps(shipped), encoding="utf-8")
    anki_mw.addonManager.writeAddonMeta(FOLDER, {"config": {"_config_version": 2, "speed_step": 1.3}})
    asked = import_runtime_addon_module(".first_start")._asked()
    asked.unlink(missing_ok=True)
    yield folder
    for box in boxes():
        box.close()
    asked.unlink(missing_ok=True)
    shutil.rmtree(folder)


def wait_a_little() -> None:
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        _run_event_loop_step()


def config(anki_mw) -> dict[str, Any]:
    return import_runtime_addon_module(".runtime").config()


def test_the_originals_data_comes_over_and_it_is_turned_off(anki_mw, original: Path) -> None:
    configure(anki_mw, speed_step=1.5)
    version = config(anki_mw)["_config_version"]
    runtime, undo = import_runtime_addon_module(".runtime"), import_runtime_addon_module(".persistent_undo")
    theirs = undo.Journal(original / "user_files" / undo.DB_FILENAME)
    values = dict.fromkeys(undo._COLUMNS[1:-2], 0) | {"collection_id": "imported", "new_filename": "a__aqe_1.mp3"}
    theirs.append(values)
    theirs.close()
    first_start = import_runtime_addon_module(".first_start")
    first_start.look_for_original()
    answer("Import its settings", QMessageBox.StandardButton.Yes)
    answer("Turn Anki Audio Quick Editor off?", QMessageBox.StandardButton.Yes)
    assert config(anki_mw)["speed_step"] == 1.3
    assert config(anki_mw)["repeat_playback_by_default"] is True  # as there, though it was never saved (SPEC C56)
    assert config(anki_mw)["show_graph_by_default"] is False
    assert config(anki_mw)["_config_version"] == version
    assert not anki_mw.addonManager.isEnabled(FOLDER)
    runtime.persistent_undo().wait()
    ours = undo.Journal(runtime.ADDON_DIR / "user_files" / undo.DB_FILENAME)
    assert [row.new_filename for row in ours.recent_undoable("imported", 0, 0, limit=9)] == ["a__aqe_1.mp3"]
    ours.close()
    meta = json.loads((original / "meta.json").read_text(encoding="utf-8"))
    assert meta["config"] == {"_config_version": 2, "speed_step": 1.3}, "the original's own settings were changed"

    configure(anki_mw, show_graph_by_default=True)  # chosen here, and our own default
    first_start.import_original(original)  # once more, from Settings
    assert config(anki_mw)["show_graph_by_default"] is True

    first_start.look_for_original()  # the next start
    wait_a_little()
    assert not boxes(), "it was asked twice"


def test_without_the_import_the_original_can_still_be_turned_off(anki_mw, original: Path) -> None:
    del original
    configure(anki_mw, speed_step=1.5)
    import_runtime_addon_module(".first_start").look_for_original()
    answer("Import its settings", QMessageBox.StandardButton.No)
    answer("Turn Anki Audio Quick Editor off?", QMessageBox.StandardButton.No)
    assert config(anki_mw)["speed_step"] == 1.5
    assert anki_mw.addonManager.isEnabled(FOLDER)


def test_the_question_comes_again_when_anki_is_closed_over_it(anki_mw, original: Path) -> None:
    del anki_mw, original
    first_start = import_runtime_addon_module(".first_start")
    first_start.look_for_original()
    wait_for_condition(lambda: len(boxes()) == 1, timeout=10.0, message="no question")
    assert not first_start._asked().exists()
    first_start.look_for_original()  # another profile is opened meanwhile
    wait_a_little()
    assert len(boxes()) == 1
    answer("Import its settings", QMessageBox.StandardButton.No)
    answer("Turn Anki Audio Quick Editor off?", QMessageBox.StandardButton.No)
    assert first_start._asked().exists()


def test_without_the_original_nothing_is_asked(anki_mw) -> None:
    del anki_mw
    first_start = import_runtime_addon_module(".first_start")
    first_start.look_for_original()
    wait_a_little()
    assert not boxes()
    assert not first_start._asked().exists()


def test_settings_take_the_originals_data_over_later(anki_mw, original: Path) -> None:
    """After a No at the first start; what was made here since stays (SPEC C51)."""
    first_start = import_runtime_addon_module(".first_start")
    from aqt.utils import closeTooltip

    first_start._asked().touch()
    configure(anki_mw, speed_step=1.5, volume_step_db=7)
    dialog = open_settings_dialog(anki_mw)
    offer = '[data-testid="settings-import"]'
    try:
        wait_for_js_condition(dialog.web, f"!document.querySelector('{offer}').hidden", lambda shown: shown is True)
        click_selector(dialog.web, offer)
        answer("Import settings, presets", QMessageBox.StandardButton.No)
        wait_a_little()
        assert config(anki_mw)["speed_step"] == 1.5
        click_selector(dialog.web, offer)
        answer("Import settings, presets", QMessageBox.StandardButton.Yes)
        labels = [w for w in QApplication.topLevelWidgets() if isinstance(w, QLabel) and w.isVisible()]
        assert any("were imported" in label.text() for label in labels), "nothing says that it worked"
        closeTooltip()
        answer("Turn Anki Audio Quick Editor off?", QMessageBox.StandardButton.No)
        assert (config(anki_mw)["speed_step"], config(anki_mw)["volume_step_db"]) == (1.3, 7)
        shown = "document.querySelector('[data-testid=\"speed-step\"]')?.value"
        wait_for_js_condition(dialog.web, shown, lambda value: value == "1.3")
    finally:
        dialog.reject()


@pytest.fixture
def second_copy(anki_mw) -> Iterator[Path]:
    """This add-on, whose folder has a number here as from AnkiWeb, once more from a file."""
    second = import_runtime_addon_module(".second_copy")
    folder = Path(anki_mw.addonManager.addonsFolder(SECOND))
    folder.mkdir()
    (folder / "__init__.py").touch()
    (folder / "manifest.json").write_text('{"package": "snappy_audio_editor"}', encoding="utf-8")
    kept = second.kept(import_runtime_addon_module(".runtime").ADDON_DIR)
    kept.unlink(missing_ok=True)
    anki_mw.__dict__.pop(second.LOOKED, None)
    yield folder
    for box in boxes():
        box.close()
    kept.unlink(missing_ok=True)
    anki_mw.__dict__.pop(second.LOOKED, None)
    shutil.rmtree(folder)


def look_again(anki_mw) -> None:
    second = import_runtime_addon_module(".second_copy")
    anki_mw.__dict__.pop(second.LOOKED, None)  # Anki was started again
    second.look_for_second_copy()


def press(text: str) -> None:
    wait_for_condition(lambda: len(boxes()) == 1, timeout=10.0, message="no question")
    next(button for button in boxes()[0].buttons() if text in button.text()).click()


def test_of_two_copies_the_chosen_one_is_turned_off(anki_mw, second_copy: Path) -> None:
    del second_copy
    look_again(anki_mw)
    import_runtime_addon_module(".second_copy").look_for_second_copy()  # the other copy looks as well
    press("from a file")
    wait_a_little()
    assert not boxes(), "it was asked twice"
    assert not anki_mw.addonManager.isEnabled(SECOND)
    look_again(anki_mw)
    wait_a_little()
    assert not boxes(), "one of them is off"


def test_two_copies_can_be_kept(anki_mw, second_copy: Path) -> None:
    look_again(anki_mw)
    press("Keep both")
    assert anki_mw.addonManager.isEnabled(SECOND)
    look_again(anki_mw)
    wait_a_little()
    assert not boxes()
    second = import_runtime_addon_module(".second_copy")
    second.kept(import_runtime_addon_module(".runtime").ADDON_DIR).unlink()
    second.kept(second_copy).parent.mkdir()
    second.kept(second_copy).touch()  # the other copy asked then
    look_again(anki_mw)
    wait_a_little()
    assert not boxes()
