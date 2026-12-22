"""The Batch window: opened with the browser's notes, it runs the operation in Anki's background (F-BAT-06)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import runtime
from .batch import Report, Tools, read_request, run
from .editor import model_keeper
from .pause_artifacts import new_run
from .presets import read_presets
from .run_dialog import RunController
from .toolbar import quick_settings

if TYPE_CHECKING:
    from .contracts import BatchPreset, BatchView, DialogCommand, FieldGroup
    from .dialog_host import HostDialog

TITLE = "Run Audio Batch Operation"
logger = logging.getLogger(__name__)


def field_groups(col: Any, note_ids: Sequence[int]) -> list[FieldGroup]:
    """The notes' types by name, each with its fields (F-BAT-02)."""
    ids = ",".join(str(int(note_id)) for note_id in note_ids)
    types = [col.models.get(mid) for mid in col.db.list(f"select distinct mid from notes where id in ({ids})")]
    groups: list[FieldGroup] = [
        {"name": kind["name"], "fields": [field["name"] for field in kind["flds"]]} for kind in types if kind
    ]
    return sorted((group for group in groups if group["fields"]), key=lambda group: group["name"].casefold())


def view(config: dict[str, Any], notes: int, groups: list[FieldGroup]) -> BatchView:
    presets: list[BatchPreset] = []
    try:
        presets = [
            {"id": p.id, "name": p.name, "transforms": bool(p.steps), "graph": p.graph is not None}
            for p in read_presets(config)
        ]
    except ValueError as error:
        logger.warning("batch: the saved presets are not used: %s", error)
    return {"view": "batch", "notes": notes, "groups": groups, "presets": presets, "quick": quick_settings(config)}


def open_batch(browser: Any, note_ids: list[int], groups: list[FieldGroup]) -> HostDialog:
    from .dialog_host import host

    controller = BatchController(browser, note_ids)
    return host().open(TITLE, view(runtime.config(), len(note_ids), groups), controller, over=browser)


class BatchController(RunController):
    canceling = "Cancel requested; stopping after the current note."
    failed = "Batch operation failed: {error}"
    report: Report | None = None  # once the run is over

    def begin(self, command: DialogCommand) -> Callable[[], Report]:
        config = runtime.config()
        request = read_request(command, config)
        assert mw is not None and mw.col is not None
        col, artifacts = mw.col, runtime.artifact_root()
        tools = Tools(
            config=config,
            media_dir=Path(col.media.dir()),
            output_dir=runtime.output_dir(),
            artifact_dir=lambda name: new_run(artifacts, name),
            call=runtime.client().call,
            add_media=lambda path: col.media.add_file(str(path)),
        )
        model_keeper().used()

        def log(line: str, report: Report) -> None:
            self.log(line, report.processed, report.total, report.failures, report.progress if report.processed else "")

        return lambda: run(col, self.note_ids, request, tools, self.canceled, log)

    def end(self, result: Report) -> str:
        self.report = result
        if result.changes is not None:
            from aqt.operations import on_op_finished

            assert mw is not None
            on_op_finished(mw, SimpleNamespace(changes=result.changes), self.browser)  # type: ignore[arg-type]
        runtime.clean_up_artifacts()
        return result.summary
