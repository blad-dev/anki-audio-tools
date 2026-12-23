"""When triggers run: after a note is added, and after an editor saved one (F-TRG-02)."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import Any

from aqt import mw

from . import runtime
from .triggers import KEY, Triggers, jobs_for

SAVED_MS = 1000
BY_A_TRIGGER = object()  # who made a change, for Anki's operation_did_execute

_triggers: Triggers | None = None
_changed: dict[int, Any] = {}  # what editors were given since the last operation


def on_note_added(note: Any) -> None:
    _run("add", note)


def on_note_changed(note: Any) -> None:
    """The page of an editor of Anki's gave ``note`` a field anew, perhaps the same; Anki stores it soon."""
    if getattr(note, "id", 0):
        _changed[note.id] = note


def on_operation(initiator: Any) -> None:
    """An operation changed a note's text. Only an editor's save counts, and not in the Add window. The editor may show
    the next note by now: which one was stored tells the time of its change."""
    from aqt.editor import Editor, EditorMode

    if not isinstance(initiator, Editor) or initiator.editorMode is EditorMode.ADD_CARDS:
        return
    assert mw is not None and mw.col is not None and mw.col.db is not None
    changed = list(_changed.values())
    _changed.clear()
    times = "select mod from notes where id = ?"
    stored = [note for note in changed if mw.col.db.scalar(times, note.id) not in (None, note.mod)]
    if not stored and initiator.note is not None:
        stored = [initiator.note]
    for note in stored:
        _run("edit", note)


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
        if not asked.done():
            asked.set_result(mw.taskman.run_in_background(work))

    def ask_once_saved() -> None:
        """Afterwards Anki's windows read the note anew: what is being typed there has to be in it."""
        from aqt.editor import Editor

        from .editor_session import SESSIONS, TYPING_S, later

        now = time.monotonic()
        typing = [
            editor
            for editor, session in list(SESSIONS.items())
            if isinstance(editor, Editor) and editor.note and editor.web and now - session.typed_at < TYPING_S
        ]
        if not typing:
            ask()
            return
        left = set(map(id, typing))

        def saved(editor: Any) -> None:
            left.discard(id(editor))
            if not left:
                ask()

        for editor in typing:
            editor.call_after_note_saved(lambda editor=editor: saved(editor), keepFocus=True)
        later(SAVED_MS, ask)  # a page that has just closed never answers

    triggers = _triggers
    runtime.run_on_main(ask_once_saved)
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
    _changed.clear()
