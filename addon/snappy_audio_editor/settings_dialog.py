"""The Settings window: it shows the config, saves what the user changed and runs the Diagnostics buttons (F-SET)."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import aqt
from aqt import mw
from aqt.utils import supportText, tooltip

from . import runtime
from .errors import AQE_FILE_REVEAL_FAILED, AQE_RUNTIME_ASSET_MISSING, AQE_SETTINGS_INVALID_PAYLOAD
from .l10n import tr
from .settings import changes, checked, settings_config
from .shortcuts import default_shortcuts
from .text_size import KEY as SIZE_KEY
from .text_size import size_percent

if TYPE_CHECKING:
    from concurrent.futures import Future

    from .contracts import DiagnosticsEvent, DialogView, NoteTypeFields, SettingsAbout, SettingsConfig
    from .dialog_host import HostDialog

TITLE = tr("Snappy Audio Editor - Settings")
SIZE = (900, 640)
UNSAVED_QUESTION = tr("Save your changes to the settings?")
RESET = tr("Reset Defaults")
RESET_QUESTION = tr(
    "Reset all Snappy Audio Editor settings to their defaults? Your presets and triggers are deleted, too."
)
IMPORT_QUESTION = (
    tr("Import settings, presets, triggers and undo history from Anki Audio Quick Editor?")
    + "\n\n"
    + tr("Settings you changed there replace the ones here. Presets and triggers you made here stay.")
    + " "
    + tr("Nothing is changed or deleted there.")
)
logger = logging.getLogger(__name__)

HEALTH_TIMEOUT_SECONDS = 120
DiagnosticsJob = Literal["health-check", "repair-engine", "install-engine", "support-report", "show-log"]
SHOWN = {
    "support-report": (tr("The support report file was not found."), tr("Support report revealed: {0}")),
    "show-log": (tr("The Snappy Audio Editor log file was not found."), tr("Log file opened: {0}")),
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
        dialog = host().open(TITLE, controller.view(), controller, size=SIZE)
        dialog.may_close = lambda: controller.may_close(dialog)
        # Anki asks the windows it knows before it quits or changes the profile (SPEC C25).
        aqt.dialogs.register_dialog(TITLE, open_settings, dialog)
        _open = dialog, controller
    dialog, controller = _open
    if on_closed is not None:
        controller.waiting.append(on_closed)
    host().to_front(dialog)
    return dialog


def show_setting(key: Literal["batch_warn_before_replacing"]) -> None:
    """Open the window at a setting that was changed elsewhere, and point at it."""
    dialog = open_settings()
    assert _open is not None
    _open[1].point_at(dialog, key)


class SettingsController:
    def __init__(self, shown: SettingsConfig) -> None:
        self.shown = shown
        self.saved = False
        self.unsaved = False  # the page shows changes that are not saved
        self.waiting: list[Closed] = []
        self._running: set[str] = set()
        self._original: Path | None = None  # its folder, once it was found

    def view(self) -> DialogView:
        return {"view": "settings", "config": self.shown, "about": about(), "shortcuts": default_shortcuts()}

    def point_at(self, dialog: HostDialog, key: Literal["batch_warn_before_replacing"]) -> None:
        """Changes that are not saved yet stay; of this setting the window shows what is saved."""
        value = settings_config(runtime.config())[key]
        self.shown[key] = value
        dialog.send({"type": "show-setting", "setting": key, "value": value})

    def note_types(self, dialog: HostDialog) -> None:
        from aqt.operations import QueryOp

        def tell(found: list[NoteTypeFields]) -> None:
            if dialog.controller is self:
                dialog.send({"type": "note-types", "note_types": found})

        if mw is not None and mw.col is not None:
            QueryOp(parent=dialog, op=note_types, success=tell).run_in_background()

    def look_for_original(self, dialog: HostDialog) -> None:
        """It reads every add-on's folder: off the main thread."""
        from .original_import import find_original

        assert mw is not None
        addons = Path(mw.addonManager.addonsFolder())

        def found(future: Future[Path | None]) -> None:
            self._original = future.result()
            if self._original is not None and dialog.controller is self:
                dialog.send({"type": "original-found"})

        mw.taskman.run_in_background(lambda: find_original(addons), found, uses_collection=False)

    def _import(self, dialog: HostDialog) -> None:
        from .first_start import ask, import_original

        original = self._original
        if original is None or self.unsaved:
            return

        def answered(yes: bool) -> None:
            if yes and dialog.controller is self and not self.unsaved:
                try:
                    import_original(original)
                except OSError as error:
                    logger.warning("the original's settings could not be written", exc_info=True)
                    _refuse(dialog, tr("The settings could not be saved: {0}", error.strerror or error))
                else:
                    tooltip(tr("The old settings were imported."), period=5000, parent=dialog)

        ask(IMPORT_QUESTION, answered, dialog)

    def on_command(self, dialog: HostDialog, command: Any) -> None:
        name = command["cmd"]
        if name == "settings-save":
            self._save(dialog, command.get("config"), stay=bool(command.get("apply")))
        elif name == "note-types":
            self.note_types(dialog)
            self.look_for_original(dialog)
        elif name == "settings-import":
            self._import(dialog)
        elif name in ("health-check", "repair-engine", "support-report", "show-log"):
            self._run(dialog, name)
        elif name == "settings-changed":
            self.unsaved = command["unsaved"]
            self.follow(dialog)
        elif name == "close" and not self.unsaved:
            dialog.reject()
        elif name in ("close", "settings-reset", "check-media", "install-engine"):
            from aqt.qt import QTimer

            # They open a window with an event loop of its own: not inside the page's call.
            act = {"settings-reset": self._reset, "check-media": check_media}.get(name, self._choose_engine)
            QTimer.singleShot(0, dialog.reject if name == "close" else lambda: act(dialog))

    def _choose_engine(self, dialog: HostDialog) -> None:
        from aqt.qt import QFileDialog

        path, _filter = QFileDialog.getOpenFileName(dialog, tr("Install engine from file"), "", "ZIP (*.zip)")
        if path and dialog.controller is self:
            self._run(dialog, "install-engine", Path(path))

    def _run(self, dialog: HostDialog, job: DiagnosticsJob, file: Path | None = None) -> None:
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
                    send({"type": "diagnostics", "job": job, "text": tr("Health check completed"), "report": result})
                elif isinstance(result, str):
                    send({"type": "diagnostics", "job": job, "text": result})
                elif dialog.controller is self:
                    send({"type": "diagnostics", "job": job, "text": show(job, result)})
            except Exception as error:  # shown to the user, who is looking for an error already
                from .engine_install import InstallError, StoppedError

                if isinstance(error, InstallError | StoppedError):
                    logger.warning("%s: %s", job, error)
                else:
                    logger.exception("%s failed", job)
                code = AQE_RUNTIME_ASSET_MISSING if job.endswith("engine") else AQE_FILE_REVEAL_FAILED
                send({"type": "diagnostics", "job": job, "text": str(error), "code": code})

        work: dict[DiagnosticsJob, Callable[[], Any]] = {
            "health-check": lambda: health_report(tell),
            "repair-engine": lambda: runtime.engine_setup().repair(tell),
            "install-engine": lambda: runtime.engine_setup().from_file(cast("Path", file), tell),
            "support-report": lambda: support_report(tell),
            "show-log": runtime.log_path,
        }
        mw.taskman.run_in_background(work[job], done, uses_collection=False)

    def on_close(self) -> None:
        global _open
        _open = None
        aqt.dialogs.markClosed(TITLE)
        for closed in self.waiting:
            try:
                closed(self.saved)
            except Exception:  # the window closes all the same, and the other editors hear of it
                logger.exception("an editor does not show the new settings")

    def _save(self, dialog: HostDialog, sent: object, stay: bool) -> None:
        try:
            on_page = checked(sent)
            changed = changes(self.shown, on_page)
        except ValueError as error:
            logger.warning("the settings were not saved: %s", error)
            _refuse(dialog, str(error))
            return
        if not self._write(dialog, {**runtime.config(), **changed}):
            return
        if not stay:
            dialog.accept()
            return
        # Not what an editor saved meanwhile: the next Save would take it for a change made here, and undo it.
        self.shown = cast("SettingsConfig", on_page)
        if SIZE_KEY in changed:
            dialog.enlarge(size_percent(runtime.config()), SIZE)
        dialog.send({"type": "settings-applied"})

    def may_close(self, dialog: HostDialog) -> bool:
        """Changes are not lost without a word (SPEC C25)."""
        if not self.unsaved:
            return True
        from aqt.qt import QMessageBox

        save, discard, cancel = (getattr(QMessageBox.StandardButton, name) for name in ("Save", "Discard", "Cancel"))
        answer = QMessageBox.question(dialog, TITLE, UNSAVED_QUESTION, save | discard | cancel, save)
        if answer == cancel:
            dialog.once_closed = None  # Anki does not quit either
        if answer == save and dialog.controller is self:
            dialog.run_js("__snappyDialogSave()")  # it closes the window, unless something in it can't be saved
        return answer == discard and dialog.controller is self

    def _reset(self, dialog: HostDialog) -> None:
        from aqt.qt import QMessageBox

        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        if QMessageBox.warning(dialog, RESET, RESET_QUESTION, yes | no, no) != yes or dialog.controller is not self:
            return
        assert mw is not None
        addon = mw.addonManager.addonFromModule(__name__)
        defaults = mw.addonManager.addonConfigDefaults(addon)
        if defaults is None:
            QMessageBox.warning(dialog, tr("Reset Failed"), tr("Could not load config defaults."))
            return
        if self._write(dialog, defaults):
            dialog.accept()

    def follow(self, dialog: HostDialog) -> None:
        """Show what was saved elsewhere, unless changes made here are not saved yet. Those stay, and what the window
        saves then is only what was changed in it."""
        now = settings_config(runtime.config())
        if now != self.shown and not self.unsaved:
            self.shown = now
            dialog.send(self.view())
            if self._original is not None:
                dialog.send({"type": "original-found"})

    def _write(self, dialog: HostDialog, config: dict[str, Any]) -> bool:
        """False when the disk is full, say: the window then stays, with all that was changed in it."""
        before = self.shown, self.saved
        self.shown, self.saved = settings_config(config), True
        try:
            runtime.save_config(config)
        except OSError as error:
            logger.warning("the settings could not be written", exc_info=True)
            self.shown, self.saved = before
            _refuse(dialog, tr("The settings could not be saved: {0}", error.strerror or error))
            return False
        return True


def _refuse(dialog: HostDialog, text: str) -> None:
    """The window stays open and says why. Anki, if it was about to quit, stays open as well."""
    dialog.once_closed = None
    dialog.send({"type": "settings-error", "text": text, "code": AQE_SETTINGS_INVALID_PAYLOAD})


def note_types(col: Any) -> list[NoteTypeFields]:
    return [
        {"id": int(model["id"]), "name": model["name"], "fields": [field["name"] for field in model["flds"]]}
        for model in col.models.all()
    ]


def on_settings_saved() -> None:
    """By an editor's "Save as default", say."""
    if _open is not None:
        _open[1].follow(_open[0])


def on_note_types_changed() -> None:
    if _open is not None:
        _open[1].note_types(_open[0])


def on_engine_status(text: str) -> None:
    if _open is not None:
        _open[0].send({"type": "engine-status", "text": text})


def about() -> SettingsAbout:
    assert mw is not None
    release = runtime.release_info()
    return {
        "version": runtime.VERSION,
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
    tell(0, tr("Inspecting collection"))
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
            tell(int(update["fraction"] * 100), tr("Checking {0}", update["check"]))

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
    tell(20, tr("Collecting environment"))
    release, diagnostics = runtime.release_info(), runtime.diagnostics()
    described = {
        "Add-on version": runtime.VERSION,
        "Release commit": release.get("commit_hash", ""),
        "Release message": release.get("commit_message", ""),
        "Add-on folder": str(runtime.ADDON_DIR),
        "Log file": str(diagnostics.log_path),
        "Anki": supportText().replace("\n", " | "),
    }
    tell(50, tr("Checking the audio engine"))
    engine = engine_health(lambda done, text: tell(50 + done // 4, text))
    tell(75, tr("Reading recent logs"))
    text = report_text(
        diagnostics,
        about=described,
        engine=engine,
        crash_log=Path(os.path.join(mw.pm.base, "crash.log")),
        profile=mw.pm.name or "",
    )
    tell(90, tr("Writing support report"))
    return write_report(runtime.USER_FILES, text)


def show(job: DiagnosticsJob, path: Path) -> str:
    """Show the file in the file manager; what to say then."""
    from . import file_reveal

    missing, shown = SHOWN[job]
    try:
        file_reveal.reveal(path)
    except FileNotFoundError:
        raise FileNotFoundError(missing) from None
    return shown.format(path)


def check_media(_dialog: HostDialog) -> None:
    from aqt.mediacheck import check_media_db

    assert mw is not None
    check_media_db(mw)
