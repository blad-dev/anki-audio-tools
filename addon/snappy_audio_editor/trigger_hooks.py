"""When triggers run: after a note is added, and after an editor saved one (F-TRG-02)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import Any

from aqt import mw

from . import runtime
from .triggers import KEY, Triggers, jobs_for

BY_A_TRIGGER = object()  # who made a change, for Anki's operation_did_execute

_triggers: Triggers | None = None


def on_note_added(note: Any) -> None:
    _run("add", note)


def on_operation(initiator: Any) -> None:
    """An operation changed a note's text. Only an editor's save counts, and not in the Add window."""
    from aqt.editor import Editor, EditorMode

    if not isinstance(initiator, Editor) or initiator.editorMode is EditorMode.ADD_CARDS:
        return
    if initiator.note is not None:
        _run("edit", initiator.note)


def on_note_edited(note: Any) -> None:
    _run("edit", note)


def _run(event: str, note: Any) -> None:
    global _triggers
    assert mw is not None
    config = runtime.config()
    if mw.col is None or not config.get(KEY):
        return
    if _triggers is None or _triggers.col is not mw.col:
        _triggers = Triggers(mw.col, runtime.artifact_root(), _start, _alone)
        _triggers.on_changes = lambda changes: runtime.run_on_main(lambda: _publish(changes))
    triggers = _triggers
    jobs = jobs_for(event, note, config, lambda: runtime.batch_tools(config))
    if jobs:
        from .editor_session import model_keeper

        model_keeper().used()
        triggers.add([job._replace(tools=job.tools._replace(call=_call(triggers, job))) for job in jobs])


def _call(triggers: Triggers, job: Any) -> Callable[[str, dict[str, Any]], Any]:
    """The engine for ``job``; what it does is given up once the job is obsolete."""
    client = runtime.client()
    return lambda method, params: client.call(method, params, canceled=lambda: triggers.obsolete(job))


def _start(work: Callable[[], None]) -> None:
    """Not in the thread Anki uses the collection in: it would wait for every render, and the user for it."""
    assert mw is not None
    mw.taskman.run_in_background(work, uses_collection=False)


def _alone(work: Callable[[], Any]) -> Any:
    """Anki has this asked for on the main thread. That one may never get to it once the profile closes, and Anki waits
    for this thread at its end; ``work`` itself does nothing then either."""
    asked: Future[Future[Any]] = Future()

    def ask() -> None:
        assert mw is not None
        asked.set_result(mw.taskman.run_in_background(work))

    triggers = _triggers
    runtime.run_on_main(ask)
    while not wait([asked], timeout=0.2).done:
        if _triggers is not triggers:
            return None
    return asked.result().result()


@runtime.main_thread_work("trigger_done")
def _publish(changes: Any) -> None:
    from aqt import gui_hooks

    if mw is not None and mw.col is not None:
        mw.update_undo_actions()
        gui_hooks.operation_did_execute(changes, BY_A_TRIGGER)


def shutdown() -> None:
    global _triggers
    if _triggers is not None:
        _triggers.stop()
        _triggers = None
