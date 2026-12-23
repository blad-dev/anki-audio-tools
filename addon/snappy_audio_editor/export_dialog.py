"""The Export window: the browser's notes, where to export to, and the run in Anki's background (F-EXP-03, F-EXP-05)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import runtime
from .export import EXTENSIONS, Report, read_notes, read_request, run
from .l10n import tr
from .run_dialog import RunController

if TYPE_CHECKING:
    from .contracts import ExportStartCommand, FieldGroup
    from .dialog_host import HostDialog

TITLE = tr("Export Audio")
FILTERS = {"zip": "Zip archives (*.zip)", "combined_mp3": "MP3 audio (*.mp3)"}


def open_export(browser: Any, note_ids: list[int], groups: list[FieldGroup], chosen: list[FieldGroup]) -> HostDialog:
    from .dialog_host import host

    controller = ExportController(browser, note_ids)
    return host().open(TITLE, {"view": "export", "groups": groups, "chosen": chosen}, controller, over=browser)


class ExportController(RunController):
    canceling = tr("Cancel requested. The current file may finish first.")
    failed = tr("Audio export failed: {0}")

    def on_command(self, dialog: HostDialog, command: Any) -> None:
        if command["cmd"] == "choose-destination":
            from aqt.qt import QTimer

            # The file dialog has its own event loop: not inside the page's call.
            QTimer.singleShot(0, lambda: self._choose_destination(dialog, command["mode"]))
        else:
            super().on_command(dialog, command)

    def _choose_destination(self, dialog: HostDialog, mode: str) -> None:
        path = ask_destination(dialog, mode)
        if path and dialog.controller is self:
            dialog.send({"type": "destination", "path": path})

    def begin(self, command: ExportStartCommand) -> Callable[[], Report]:
        request = read_request(command)
        assert mw is not None and mw.col is not None
        col, media_dir, client = mw.col, Path(mw.col.media.dir()), runtime.client()

        workers = runtime.background_workers()

        def call(method: str, params: dict[str, Any]) -> Any:
            return client.call(method, params, canceled=self.canceled)

        def log(line: str, report: Report) -> None:
            text = report.progress if report.exported else ""
            self.log(line, report.exported, report.total, report.failures, text)

        notes = read_notes(col, self.note_ids)  # read once the run asks for them
        return lambda: run(notes, request, media_dir, call, self.canceled, log, workers=workers)

    def end(self, result: Report) -> str:
        return result.summary


def ask_destination(parent: Any, mode: str) -> str:
    """The file the user names, with the mode's extension; "" for none."""
    from aqt.qt import QFileDialog

    extension = EXTENSIONS[mode]
    name = f"anki-audio-export-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}{extension}"
    while True:
        chosen, _filter = QFileDialog.getSaveFileName(parent, TITLE, name, FILTERS[mode])
        if not chosen or Path(chosen).suffix.lower() == extension:
            return chosen
        path = Path(chosen)  # "Deck 1.2" keeps its ".2"
        name = str(path.with_suffix(extension) if path.suffix.lower() in EXTENSIONS.values() else chosen + extension)
        if not Path(name).exists():
            return name  # else once more with the whole name: the window then asks whether to overwrite the file
