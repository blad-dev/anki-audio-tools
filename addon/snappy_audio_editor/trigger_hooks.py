"""When triggers run: after a note is added, and after an editor saved one (F-TRG-02)."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import Any

from aqt import mw

from . import runtime
from .triggers import KEY, ChosenFormats, Triggers, jobs_for, wanted_format

SAVED_MS = 1000
BY_A_TRIGGER = object()  # who made a change, for Anki's operation_did_execute

_triggers: Triggers | None = None
_chosen: ChosenFormats | None = None
_changed: dict[int, Any] = {}  # what editors were given since the last operation
_by_toolbar: dict[int, dict[str, Any]] = {}  # files by note, 0 in Add windows, with the rules there were then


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


def on_toolbar_edit(note: Any, name: str) -> None:
    """The toolbar puts ``name`` into the note, by an edit, Undo or Redo: no rule changes that sound (SPEC C49)."""
    _by_toolbar.setdefault(note.id, {})[name] = runtime.config().get(KEY)


def toolbar_format(note: Any, field: str, name: str, config: dict[str, Any]) -> str | None:
    """What the toolbar writes when it edits ``name``: a rule's format (SPEC C55), or "source" when the user chose
    another one for this sound; None when no rule converts it."""
    wanted = wanted_format(note, field, name, config)
    return "source" if wanted is not None and _formats().keeps(name, wanted) else wanted


def on_toolbar_file(note: Any, field: str, old: str, new: str, config: dict[str, Any]) -> None:
    """The toolbar made ``new`` of ``old``, still in the note. In another format than the rule's it is so because the
    user wants that: they converted it, or the file it comes from."""
    wanted = wanted_format(note, field, old, config)
    if wanted is not None and not new.lower().endswith(f".{wanted}"):
        _formats().add(new, wanted)


def _formats() -> ChosenFormats:
    global _chosen
    if _chosen is None:
        _chosen = ChosenFormats(runtime.USER_FILES)
    return _chosen


def on_note_edited(note: Any) -> None:
    _run("edit", note)


def change_record(work: Callable[[], None]) -> None:
    """``work``, in a thread, changes the file with what the rules have done; they go on with that afterwards."""
    assert mw is not None
    if mw.col is None:
        _start(work)
    else:
        _of_collection().first(work)


def _of_collection() -> Triggers:
    global _triggers
    assert mw is not None
    if _triggers is None or _triggers.col is not mw.col:
        _triggers = Triggers(mw.col, runtime.USER_FILES, _start, _alone)
        _triggers.on_changes = lambda changes: runtime.run_on_main(lambda: _publish(changes))
        _triggers.on_format_kept = lambda name, wanted: runtime.run_on_main(lambda: _formats().add(name, wanted))
    return _triggers


def _run(event: str, note: Any) -> None:
    assert mw is not None
    config = runtime.config()
    if event == "add" and 0 in _by_toolbar:
        _by_toolbar[note.id] = dict(_by_toolbar[0])
    made = [name for name, rules in _by_toolbar.get(note.id, {}).items() if rules == config.get(KEY)]
    if mw.col is None or not config.get(KEY):
        return
    triggers, keeps = _of_collection(), _formats().keeps

    def tools() -> Any:
        return runtime.batch_tools(config)

    # Those for new notes have not worked on this sound yet, so they do it once, also after the toolbar.
    jobs = jobs_for(event, note, config, tools, made if event == "edit" else (), keeps)
    if event == "add" and made:  # the rules for edits know them from now on
        jobs = [job for job in jobs_for("edit", note, config, tools, made, keeps) if job.leaves] + jobs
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
    global _triggers, _chosen
    _chosen = None
    if _triggers is not None:
        _triggers.stop()
        _triggers = None
    _changed.clear()
    _by_toolbar.clear()
