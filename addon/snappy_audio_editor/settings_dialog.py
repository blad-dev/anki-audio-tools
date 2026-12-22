"""The Settings window: it shows the config, saves what the user changed and runs the Diagnostics buttons (F-SET)."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from aqt import mw
from aqt.utils import supportText

from . import runtime
from .errors import AQE_FILE_REVEAL_FAILED, AQE_SETTINGS_INVALID_PAYLOAD
from .settings import changes, checked, settings_config

if TYPE_CHECKING:
    from concurrent.futures import Future

    from .contracts import DiagnosticsEvent, NoteTypeFields, SettingsAbout, SettingsConfig
    from .dialog_host import HostDialog

TITLE = "Snappy Audio Editor - Settings"
SIZE = (900, 640)
RESET = "Reset Defaults"
RESET_QUESTION = "Reset all Snappy Audio Editor settings to their defaults?"
logger = logging.getLogger(__name__)

HEALTH_TIMEOUT_SECONDS = 120
DiagnosticsJob = Literal["health-check", "support-report", "show-log"]
SHOWN = {
    "support-report": ("support report", "Support report revealed"),
    "show-log": ("Snappy Audio Editor log", "Log file opened"),
}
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
        self._running: set[str] = set()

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
        elif name in ("health-check", "support-report", "show-log"):
            self._run(dialog, name)
        elif name == "close":
            dialog.reject()
        elif name in ("settings-reset", "check-media"):
            from aqt.qt import QTimer

            # Both open a window with an event loop of its own: not inside the page's call.
            act = self._reset if name == "settings-reset" else check_media
            QTimer.singleShot(0, lambda: act(dialog))

    def _run(self, dialog: HostDialog, job: DiagnosticsJob) -> None:
        """Do what a Diagnostics button says, off the main thread; each one once at a time."""
        assert mw is not None
        if job in self._running:
            return
        self._running.add(job)

        def send(event: DiagnosticsEvent) -> None:
            if dialog.controller is self:
                dialog.send(event)

        def tell(percent: int, text: str) -> None:
            runtime.run_on_main(lambda: send({"type": "diagnostics", "job": job, "text": text, "percent": percent}))

        def done(future: Future[Any]) -> None:
            self._running.discard(job)
            try:
                result = future.result()
                if job == "health-check":
                    send({"type": "diagnostics", "job": job, "text": "Health check completed", "report": result})
                elif dialog.controller is self:
                    send({"type": "diagnostics", "job": job, "text": show(job, result)})
            except Exception as error:  # shown to the user, who is looking for an error already
                logger.exception("%s failed", job)
                send({"type": "diagnostics", "job": job, "text": str(error), "code": AQE_FILE_REVEAL_FAILED})

        work: dict[DiagnosticsJob, Callable[[], Any]] = {
            "health-check": lambda: health_report(tell),
            "support-report": lambda: support_report(tell),
            "show-log": runtime.log_path,
        }
        mw.taskman.run_in_background(work[job], done, uses_collection=False)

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
        runtime.diagnostics().set_debug(bool(config.get("debug_logging")))
        self.saved = True


def note_types(col: Any) -> list[NoteTypeFields]:
    return [
        {"id": int(model["id"]), "name": model["name"], "fields": [field["name"] for field in model["flds"]]}
        for model in col.models.all()
    ]


def on_engine_status(text: str) -> None:
    if _open is not None:
        _open[0].send({"type": "engine-status", "text": text})


def about() -> SettingsAbout:
    assert mw is not None
    release = runtime.release_info()
    return {
        "version": runtime.ENGINE_VERSION,
        "addon_id": mw.addonManager.addonFromModule(__name__),
        "collection": mw.col is not None,
        "folder": str(runtime.ADDON_DIR),
        "log_file": str(runtime.log_path()),
        "commit": release.get("commit_hash", ""),
        "commit_message": release.get("commit_message", ""),
        "engine_status": runtime.engine_status(),
        "platform": runtime.target(),
        "engine_folder": str(runtime.engine_path().parent),
    }


Tell = Callable[[int, str], None]  # how far a job is, in percent, and what it does now


def health_report(tell: Tell) -> dict[str, Any]:
    """What the collection holds and whether each part of the engine works (F-RUN-04); on a thread of its own."""
    tell(0, "Inspecting collection")
    return {
        "collection": collection_counts(),
        "engine": engine_health(lambda done, text: tell(5 + done * 95 // 100, text)),
    }


def collection_counts() -> dict[str, int] | None:
    if mw is None or mw.col is None:
        return None
    col = mw.col
    return {
        "decks": len(col.decks.all_names_and_ids()),
        "note_types": len(col.models.all_names_and_ids()),
        "cards": col.card_count(),
    }


def engine_health(tell: Tell) -> dict[str, Any]:
    client = runtime.client()
    until = time.monotonic() + HEALTH_TIMEOUT_SECONDS

    def progress(update: dict[str, Any]) -> None:
        if "check" in update:
            tell(int(update["fraction"] * 100), f"Checking {update['check']}")

    reply = client.call(
        "health",
        {},
        lane="interactive",
        canceled=lambda: time.monotonic() > until,
        on_progress=progress,
    )
    health: dict[str, Any] = {
        "state": runtime.engine_status(),
        "version": client.ready_info.get("engine"),
        "path": str(runtime.engine_path()),
    }
    if "ok" in reply:
        health["checks"] = {check["name"]: check.get("error", "ok") for check in reply["ok"]["checks"]}
    else:
        health["error"] = reply["error"]["message"]
    return health


def support_report(tell: Tell) -> Path:
    from .support_report import report_text, write_report

    assert mw is not None
    tell(20, "Collecting environment")
    release, diagnostics = runtime.release_info(), runtime.diagnostics()
    described = {
        "Add-on version": runtime.ENGINE_VERSION,
        "Release commit": release.get("commit_hash", ""),
        "Release message": release.get("commit_message", ""),
        "Add-on folder": str(runtime.ADDON_DIR),
        "Log file": str(diagnostics.log_path),
        "Anki": supportText().replace("\n", " | "),
    }
    tell(50, "Checking the audio engine")
    engine = engine_health(lambda done, text: tell(50 + done // 4, text))
    tell(75, "Reading recent logs")
    text = report_text(
        diagnostics, about=described, engine=engine, crash_log=Path(os.path.join(mw.pm.base, "crash.log"))
    )
    tell(90, "Writing support report")
    return write_report(runtime.ADDON_DIR / "user_files", text)


def show(job: DiagnosticsJob, path: Path) -> str:
    """Show the file in the file manager; what to say then."""
    from . import file_reveal

    name, shown = SHOWN[job]
    try:
        file_reveal.reveal(path)
    except FileNotFoundError:
        raise FileNotFoundError(f"The {name} file was not found.") from None
    return f"{shown}: {path}"


def check_media(_dialog: HostDialog) -> None:
    from aqt.mediacheck import check_media_db

    assert mw is not None
    check_media_db(mw)
