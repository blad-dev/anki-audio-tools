"""The Settings window: it shows the config, saves what the user changed and runs the Diagnostics buttons (F-SET)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import runtime
from .errors import AQE_SETTINGS_INVALID_PAYLOAD
from .settings import changes, checked, settings_config

if TYPE_CHECKING:
    from .contracts import NoteTypeFields, SettingsAbout, SettingsConfig
    from .dialog_host import HostDialog

TITLE = "Snappy Audio Editor - Settings"
SIZE = (900, 640)
RESET = "Reset Defaults"
RESET_QUESTION = "Reset all Snappy Audio Editor settings to their defaults?"
logger = logging.getLogger(__name__)

Closed = Callable[[bool], None]  # gets whether the settings changed
_open: tuple[HostDialog, SettingsController] | None = None


@runtime.main_thread_work("open_settings")
def open_settings(on_closed: Closed | None = None) -> HostDialog:
    """Show the window, or bring the open one to the front."""
    from .dialog_host import host

    global _open
    if _open is None:
        controller = SettingsController(settings_config(runtime.config()))
        dialog = host().open(
            TITLE, {"view": "settings", "config": controller.shown, "about": about()}, controller, size=SIZE
        )
        _open = dialog, controller
    dialog, controller = _open
    if on_closed is not None:
        controller.waiting.append(on_closed)
    dialog.raise_()
    dialog.activateWindow()
    return dialog


class SettingsController:
    def __init__(self, shown: SettingsConfig) -> None:
        self.shown = shown
        self.saved = False
        self.waiting: list[Closed] = []

    def _note_types(self, dialog: HostDialog) -> None:
        from aqt.operations import QueryOp

        def tell(found: list[NoteTypeFields]) -> None:
            if dialog.controller is self:
                dialog.send({"type": "note-types", "note_types": found})

        if mw is not None and mw.col is not None:
            QueryOp(parent=dialog, op=note_types, success=tell).run_in_background()

    def on_command(self, dialog: HostDialog, command: Any) -> None:
        name = command["cmd"]
        if name == "settings-save":
            self._save(dialog, command.get("config"))
        elif name == "note-types":
            self._note_types(dialog)
        elif name == "close":
            dialog.reject()
        elif name in ("settings-reset", "check-media"):
            from aqt.qt import QTimer

            # Both open a window with an event loop of its own: not inside the page's call.
            act = self._reset if name == "settings-reset" else check_media
            QTimer.singleShot(0, lambda: act(dialog))

    def on_close(self) -> None:
        global _open
        _open = None
        for closed in self.waiting:
            closed(self.saved)

    def _save(self, dialog: HostDialog, sent: object) -> None:
        try:
            changed = changes(self.shown, checked(sent))
        except ValueError as error:
            logger.warning("the settings were not saved: %s", error)
            dialog.send({"type": "settings-error", "text": str(error), "code": AQE_SETTINGS_INVALID_PAYLOAD})
            return
        self._write({**runtime.config(), **changed})
        dialog.accept()

    def _reset(self, dialog: HostDialog) -> None:
        from aqt.qt import QMessageBox

        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        if QMessageBox.warning(dialog, RESET, RESET_QUESTION, yes | no, no) != yes or dialog.controller is not self:
            return
        assert mw is not None
        addon = mw.addonManager.addonFromModule(__name__)
        defaults = mw.addonManager.addonConfigDefaults(addon)
        if defaults is None:
            QMessageBox.warning(dialog, "Reset Failed", "Could not load config defaults.")
            return
        self._write(defaults)
        dialog.accept()

    def _write(self, config: dict[str, Any]) -> None:
        assert mw is not None
        mw.addonManager.writeConfig(__name__, config)
        self.saved = True


def note_types(col: Any) -> list[NoteTypeFields]:
    return [
        {"id": int(model["id"]), "name": model["name"], "fields": [field["name"] for field in model["flds"]]}
        for model in col.models.all()
    ]


def about() -> SettingsAbout:
    assert mw is not None
    release = release_info()
    return {
        "version": runtime.ENGINE_VERSION,
        "addon_id": mw.addonManager.addonFromModule(__name__),
        "collection": mw.col is not None,
        "folder": str(runtime.ADDON_DIR),
        "log_file": str(runtime.log_path()),
        "commit": release.get("commit_hash", ""),
        "commit_message": release.get("commit_message", ""),
        "platform": runtime.target(),
        "engine_folder": str(runtime.engine_path().parent),
    }


def release_info() -> dict[str, str]:
    """Which commit this copy was built from; a copy run from the source has no such file."""
    try:
        found = json.loads((runtime.ADDON_DIR / "release_info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(key): str(value) for key, value in found.items()} if isinstance(found, dict) else {}


def check_media(_dialog: HostDialog) -> None:
    from aqt.mediacheck import check_media_db

    assert mw is not None
    check_media_db(mw)
