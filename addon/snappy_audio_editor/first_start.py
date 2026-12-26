"""The first start next to the original add-on (D14): bring its data along, and turn it off. Each is asked once."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw
from aqt.qt import QMessageBox, QWidget

from . import original_import, runtime, trigger_hooks
from .l10n import tr

if TYPE_CHECKING:
    from concurrent.futures import Future

ASKED = "original_import_asked"  # a file in user_files, which updates keep
IMPORTED = "imported"  # its text after a Yes
TITLE = "Snappy Audio Editor"
IMPORT = (
    tr("Anki Audio Quick Editor is installed. Import its settings, presets, triggers and undo history?")
    + "\n\n"
    + tr("Nothing is changed or deleted there.")
)
TURN_OFF = (
    tr("Turn Anki Audio Quick Editor off? With both add-ons on, each audio field has two editors.")
    + "\n\n"
    + tr("This takes effect when Anki is started again. You can turn it on again in Tools → Add-ons.")
)
logger = logging.getLogger(__name__)
_asking = False


def look_for_original() -> None:
    """At each start until it was found and asked about; it reads every add-on's folder, off the main thread."""
    assert mw is not None
    addons, asked = Path(mw.addonManager.addonsFolder()), _asked()

    def look() -> Path | None:
        return None if asked.exists() else original_import.find_original(addons)

    mw.taskman.run_in_background(look, runtime.main_thread_work("original_found")(_found), uses_collection=False)


def _asked() -> Path:
    return runtime.USER_FILES / ASKED


def _found(future: Future[Path | None]) -> None:
    global _asking
    original = future.result()
    if original is None or _asking:
        return
    _asking = True

    def answered(yes: bool) -> None:
        global _asking
        _asking = False
        _asked().parent.mkdir(exist_ok=True)
        _asked().touch()  # not before: Anki may be closed over the question
        if yes:
            import_original(original)
        else:
            _offer_to_turn_off(original)

    ask(IMPORT, answered)


def import_original(original: Path) -> None:
    """Its data beside what was made here; also later, from Settings (SPEC C51)."""
    assert mw is not None
    theirs = mw.addonManager.addonMeta(original.name).get("config")
    defaults = mw.addonManager.addonConfigDefaults(mw.addonManager.addonFromModule(__name__))
    theirs = theirs if isinstance(theirs, dict) else {}
    # Its defaults come once: when it is imported again, what has our default now was chosen here.
    again = _asked().exists() and _asked().read_text(encoding="utf-8") == IMPORTED
    their_defaults = None if again else mw.addonManager.addonConfigDefaults(original.name)
    config = original_import.merged_config(theirs, runtime.config(), defaults, their_defaults)
    runtime.save_config(config)
    _asked().parent.mkdir(exist_ok=True)
    _asked().write_text(IMPORTED, encoding="utf-8")
    history = original_import.undo_history(original)
    if history is not None:
        runtime.persistent_undo().copy_from(history)

    def bring_what_rules_did() -> None:
        try:
            original_import.import_trigger_state(original, runtime.USER_FILES, config)
        except Exception:
            logger.exception("the triggers' state is not imported")
        runtime.run_on_main(lambda: _offer_to_turn_off(original))

    trigger_hooks.change_record(bring_what_rules_did)


def _offer_to_turn_off(original: Path) -> None:
    assert mw is not None
    manager = mw.addonManager
    if manager.isEnabled(original.name):
        ask(TURN_OFF, lambda yes: manager.toggleEnabled(original.name, enable=False) if yes else None)


def ask(question: str, answered: Callable[[bool], Any], parent: QWidget | None = None) -> None:
    """Without a loop of its own: Anki goes on starting behind it."""
    yes = QMessageBox.StandardButton.Yes
    box = QMessageBox(QMessageBox.Icon.Question, TITLE, question, yes | QMessageBox.StandardButton.No, parent or mw)
    box.setDefaultButton(yes)
    box.finished.connect(lambda result: answered(result == yes.value))
    box.finished.connect(box.deleteLater)
    box.open()
