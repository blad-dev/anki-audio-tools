"""What an editor shows and what runs for it: the state that editor.py and the modules beside it share."""

from __future__ import annotations

import json
import logging
import time
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from aqt import mw

from . import recording, recordings_offer, runtime
from .contracts import NEURAL_MODEL_VALUES
from .field_session import FieldSession
from .graph_prefetch import GraphPrefetch
from .l10n import tr
from .models import HOLDERS, ModelKeeper
from .sound_refs import (
    SoundReference,
    supported_sound_references,
)
from .stand_in import StandIn
from .toolbar import graph_settings, toolbar_buttons

if TYPE_CHECKING:
    from .contracts import (
        BridgeEvent,
        GraphSettings,
        HistoryEvent,
        SourceEvent,
        StatusEvent,
        StatusKind,
    )

log = logging.getLogger(__name__)
STILL_PROCESSING = tr("Still processing. Please wait.")
STOPPED = tr("Stopped. The note is as it was.")
NO_AUDIO = tr("No [sound:...] reference found in the current field.")
REFERENCED_AUDIO_MISSING = tr("The referenced audio file was not found in Anki's media folder.")
TYPING_S = 1.5  # the page says so every 0.5 s at most, and Anki saves 0.6 s after the last key


class Take(NamedTuple):
    """A recording of the user's voice for a field's graph, until its pitch is on the page (F-REC-01)."""

    ord: int
    settings: GraphSettings
    recording: recording.Recording


class EditorSession:
    """What the editor currently shows: one note load, identified by its token."""

    __slots__ = (
        "behind",
        "copies",
        "fields",
        "lost",
        "missed",
        "note",
        "recorded",
        "requests",
        "restoring",
        "sharing",
        "take",
        "takes",
        "token",
        "typed_at",
        "unseen",
    )

    def __init__(self, token: str, fields: dict[int, list[FieldSession]], note: Any = None) -> None:
        self.token = token
        self.note = note
        self.fields = fields  # each audio field's files in field order (SPEC C8)
        self.requests: dict[str, int] = {}  # running engine requests by field key
        self.lost: set[int] = set()  # fields whose audio the user removed by hand; the page knows
        # What was copied into a field (SPEC C14, C18), and whether its file was made for that.
        self.copies: dict[tuple[int, str], bool] = {}
        self.missed = False  # the editor had no note for a while, and something came for it meanwhile
        self.restoring = False  # a persistent undo is being checked on the worker thread
        self.sharing = False  # an upload runs on a worker thread (F-TB-09)
        self.take: Take | None = None  # being recorded, written or analyzed
        self.takes: dict[int, dict[str, Path]] = {}  # each field's finished ones, by file name
        self.recorded: set[str] = set()  # the files the user recorded on this note (SPEC C27)
        # Each field's changes the page has not made yet: the files it had before, and the HTML it gets.
        self.unseen: dict[int, list[tuple[list[str], str]]] = {}
        self.behind = False  # a field was changed during an operation, and is followed after it
        self.typed_at = float("-inf")  # when the page last said that the user types

    @property
    def busy(self) -> bool:
        """One operation at a time in the whole editor (F-OPS-22)."""
        files = (fs for each in self.fields.values() for fs in each)
        return self.restoring or self.sharing or self.take is not None or any(fs.busy for fs in files)


SESSIONS: weakref.WeakKeyDictionary[Any, EditorSession] = weakref.WeakKeyDictionary()
_keeper: ModelKeeper | None = None
PREFETCHES: weakref.WeakKeyDictionary[Any, GraphPrefetch] = weakref.WeakKeyDictionary()


def session_of(editor: Any) -> EditorSession | None:
    """What ``editor`` shows; None once it has let go of its note or its window has closed. Results and commands
    still under way then find neither a note nor a page."""
    if editor is None:
        return None
    session = SESSIONS.get(editor)
    if session is not None and (editor.note is None or editor.web is None):
        session.missed = True  # the page never hears of it, should the same note come back
        return None
    return session


def current_config() -> dict[str, Any]:
    return runtime.config()


def left(recorded: set[str], window: Any = None) -> None:
    """The user has left a note: what becomes of their recordings there (SPEC C27)."""
    if recorded:
        recordings_offer.offer(set(recorded), window)
        recorded.clear()  # also for the window's end


def later(ms: int, work: Callable[[], None]) -> None:
    assert mw is not None
    mw.progress.single_shot(ms, runtime.main_thread_work("editor_later")(work), False)


def prefetch(editor: Any, config: dict[str, Any], files: list[FieldSession]) -> None:
    """Have the engine analyze these files once they have stayed shown, if the editor has a Graph button (P5).

    Every file of a field counts as shown: the page does not say which one its picker is on (SPEC C8).
    """
    if all(button["command"] != "graph" for button in toolbar_buttons(config)):
        return
    prefetch = PREFETCHES.get(editor)
    if prefetch is None:
        prefetch = PREFETCHES[editor] = _make_prefetch(editor)
    settings = graph_settings(config, None)
    for fs in files:
        prefetch.add(str(analysis_source(fs)), settings)


def _make_prefetch(editor: Any) -> GraphPrefetch:
    from aqt.qt import QTimer, qconnect

    timer = QTimer()
    timer.setSingleShot(True)
    prefetch = GraphPrefetch(runtime.client, timer)
    editor_ref, prefetch_ref = weakref.ref(editor), weakref.ref(prefetch)

    @runtime.main_thread_work("graph-prefetch")
    def fire() -> None:
        editor, prefetch = editor_ref(), prefetch_ref()
        if prefetch is None:
            return
        if session_of(editor) is None:
            prefetch.clear()  # the editor closed meanwhile
        else:
            prefetch.fire()

    qconnect(timer.timeout, fire)
    return prefetch


def drop_prefetch(editor: Any, fs: FieldSession) -> None:
    """``fs``'s file is about to be replaced, was, or is being analyzed for the user."""
    prefetch = PREFETCHES.get(editor)
    if prefetch is not None:
        prefetch.drop(str(analysis_source(fs)))


def send(editor: Any, *events: BridgeEvent) -> None:
    """Deliver ``events`` to the page; before editor-core.js has loaded they wait in __snappyE."""
    editor.web.eval(events_script(events))


def events_script(events: tuple[BridgeEvent, ...] | list[BridgeEvent]) -> str:
    return (
        "(function(e){var w=window;if(w.__snappy)e.forEach(function(x){w.__snappy.receive(x)});"
        f"else(w.__snappyE=w.__snappyE||[]).push.apply(w.__snappyE,e)}})({json.dumps(events, ensure_ascii=False)})"
    )


def history_event(token: str, fs: FieldSession) -> HistoryEvent:
    undo, redo = fs.menus()
    return {"type": "history", "note": token, "ord": fs.ord, "file": fs.index, "undo": undo, "redo": redo}


def once_saved(editor: Any, work: Callable[[], object]) -> None:
    """Do ``work`` once the page has saved what the user has just typed: an edit writes every field anew, and would
    take the text away. Nobody waits for the page unless somebody types."""
    session = session_of(editor)
    typed = session is not None and time.monotonic() - session.typed_at < TYPING_S
    if isinstance(editor, StandIn):
        editor.when_current(work, typed=typed)
    elif typed:
        editor.call_after_note_saved(work, keepFocus=True)
    else:
        work()


def in_note(editor: Any, name: str) -> bool:
    return any(name == ref.filename for html in editor.note.fields for ref in supported_sound_references(html))


def is_index(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def mtime_ns(filename: str) -> int | None:
    try:
        return (media_dir() / filename).stat().st_mtime_ns
    except OSError:
        return None


def source_event(token: str, ord_: int, files: list[str], html: str | None = None) -> SourceEvent:
    event: SourceEvent = {"type": "source", "note": token, "ord": ord_, "files": files}
    if html is not None:
        event["html"] = html
    return event


def reference_of(field_html: str, fs: FieldSession) -> SoundReference | None:
    """``fs``'s reference in the field, if the field still shows its file at its position (SPEC C8)."""
    refs = supported_sound_references(field_html)
    if fs.index < len(refs) and refs[fs.index].filename == fs.current_filename:
        return refs[fs.index]
    return None


def media_dir() -> Path:
    assert mw is not None and mw.col is not None
    return Path(mw.col.media.dir())


def warm(model: object) -> None:
    """Load the model while its popover is open, so that the click does not wait for it (P4)."""
    if model not in NEURAL_MODEL_VALUES:
        return
    post_filter = bool(current_config().get("deep_filter_post_filter", True))
    model_keeper().used()
    params = {"model": model, "post_filter": post_filter}
    runtime.client().request("warm", params, callback=lambda _reply: None)  # a failure shows when it is used


def model_keeper() -> ModelKeeper:
    global _keeper
    if _keeper is None:

        def needed() -> bool:
            return bool(HOLDERS) or any(s.fields for s in map(session_of, list(SESSIONS)) if s is not None)

        def schedule(ms: int, fn: Callable[[], None]) -> None:
            assert mw is not None
            mw.progress.single_shot(ms, runtime.main_thread_work("model_keeper")(fn), False)

        _keeper = ModelKeeper(needed, lambda: runtime.client().release_models(), schedule)
    return _keeper


def analysis_source(fs: FieldSession) -> Path:
    """The file the graph analyzes: the field's current one."""
    return media_dir() / fs.current_filename


def send_error(editor: Any, token: str, ord_: int, text: str, code: str) -> None:
    send(editor, {"type": "status", "note": token, "ord": ord_, "kind": "error", "text": text, "code": code})


def send_status(editor: Any, token: str, ord_: int, kind: StatusKind, text: str) -> None:
    send(editor, {"type": "status", "note": token, "ord": ord_, "kind": kind, "text": text})


def send_aside(editor: Any, token: str, ord_: int, text: str, code: str | None = None) -> None:
    """About something the page did not wait for: whatever runs there by now goes on, and stays locked."""
    status: StatusEvent = {"type": "status", "note": token, "ord": ord_, "kind": "info", "text": text, "aside": True}
    if code is not None:
        status = {**status, "kind": "error", "code": code}
    send(editor, status)


def trash(name: str | None) -> None:
    if name is not None and mw is not None and mw.col is not None:
        media = mw.col.media
        mw.taskman.run_in_background(lambda: media.trash_files([name]))
