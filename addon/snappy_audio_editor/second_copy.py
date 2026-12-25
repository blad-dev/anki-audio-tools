"""This add-on installed twice (SPEC C50): Anki takes the file from GitHub and the one from AnkiWeb for two add-ons."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from aqt import mw
from aqt.qt import QMessageBox

from . import runtime
from .first_start import TITLE
from .l10n import tr
from .original_import import folders_of

if TYPE_CHECKING:
    from concurrent.futures import Future

PACKAGE = "snappy_audio_editor"
LOOKED = "_snappy_looked_for_second_copy"  # on Anki's main window: both copies look, and one asks
QUESTION = (
    tr("Snappy Audio Editor is installed twice: from AnkiWeb and from a file. Turn one of them off?")
    + "\n\n"
    + tr("With both on, each audio field has two toolbars, and triggers can run twice.")
    + " "
    + tr("Each copy has its own settings, presets and triggers. They are not carried over.")
    + "\n\n"
    + tr("Nothing is deleted.")
    + " "
    + tr("This takes effect when Anki is started again. You can turn it on again in Tools → Add-ons.")
)


def kept(copy: Path) -> Path:
    """The file that says that the user wants both; updates keep it."""
    return copy / "user_files" / "two_copies_kept"


def look_for_second_copy() -> None:
    """At each start; it reads every add-on's folder, off the main thread."""
    assert mw is not None
    if hasattr(mw, LOOKED):
        return
    setattr(mw, LOOKED, True)
    addons = Path(mw.addonManager.addonsFolder())

    def look() -> list[Path]:
        copies = list(folders_of(PACKAGE, addons))
        return [] if any(kept(copy).exists() for copy in copies) else copies

    mw.taskman.run_in_background(look, runtime.main_thread_work("second_copy_found")(_found), uses_collection=False)


def _found(future: Future[list[Path]]) -> None:
    assert mw is not None
    manager = mw.addonManager
    copies = [copy.name for copy in future.result() if manager.isEnabled(copy.name)]
    if len(copies) == 2:
        _ask(copies)


def _ask(copies: list[str]) -> None:
    assert mw is not None
    manager = mw.addonManager
    box = QMessageBox(QMessageBox.Icon.Question, TITLE, QUESTION, QMessageBox.StandardButton.NoButton, mw)
    for name in copies:
        text = tr("Turn off the one from AnkiWeb") if name.isdigit() else tr("Turn off the one from a file")
        button = box.addButton(text, QMessageBox.ButtonRole.ActionRole)
        assert button is not None
        button.clicked.connect(lambda _=False, name=name: manager.toggleEnabled(name, enable=False))
    both = box.addButton(tr("Keep both"), QMessageBox.ButtonRole.RejectRole)
    assert both is not None
    both.clicked.connect(lambda: _keep(runtime.USER_FILES))
    box.setDefaultButton(both)
    box.finished.connect(box.deleteLater)
    box.open()  # without a loop of its own: Anki goes on starting behind it


def _keep(folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    kept(folder.parent).touch()
