"""Before the first upload to a service: what Share does with the file (SPEC C36)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from aqt import mw
from aqt.qt import QMessageBox, QTimer

from . import runtime
from .l10n import tr

if TYPE_CHECKING:
    from collections.abc import Callable

AGREED = "share_agreed"
NAMES = {"catbox": "Catbox", "litterbox": "Litterbox"}


def agreed_targets(config: dict[str, Any]) -> list[str]:
    value = config.get(AGREED)
    return [target for target in value if target in NAMES] if isinstance(value, list) else []


def notice(filename: str, target: str) -> str:
    text = tr("“{0}” will be uploaded to {1}. Everyone who has the link can hear it.", filename, NAMES[target])
    how_long = (
        tr("The file stays there: you cannot delete it.")
        if target == "catbox"
        else tr("The file is deleted there after about 3 days.")
    )
    once = tr("This is asked only once for {0}.", NAMES[target])
    return f"{text}\n\n{how_long}\n\n{once}"


def ask_before_sharing(filename: str, target: str, window: Any, answered: Callable[[bool], object]) -> None:
    """``answered`` hears whether to upload: at once when the user agreed to this service before."""
    if target in agreed_targets(runtime.config()):
        answered(True)
        return

    def finished(_result: int) -> None:
        yes = box.clickedButton() is share
        if yes:
            assert mw is not None
            config = runtime.config()
            mw.addonManager.writeConfig(__name__, {**config, AGREED: [*agreed_targets(config), target]})
        box.deleteLater()
        answered(yes)

    box = QMessageBox(window)
    box.setWindowTitle("Snappy Audio Editor")
    box.setIcon(QMessageBox.Icon.Question)
    box.setText(notice(filename, target))
    share = box.addButton(tr("Share"), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(share)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.finished.connect(finished)
    QTimer.singleShot(0, box.open)  # not inside the page's call
