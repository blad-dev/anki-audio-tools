"""The graph, and the user's own recordings, which are drawn into it."""

from __future__ import annotations

import weakref
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from aqt import mw

from . import recording, runtime
from .errors import (
    AQE_GRAPH_ANALYSIS_FAILED,
    AQE_RECORDING_FAILED,
)
from .field_session import FieldSession
from .l10n import tr
from .new_editor import NewEditorNote
from .toolbar import graph_settings, toolbar_buttons

if TYPE_CHECKING:
    from .contracts import (
        GraphEvent,
        GraphSettings,
        RecordingEvent,
        TakeEvent,
    )
from .editor_edits import CANCELLED
from .editor_session import (
    STOPPED,
    EditorSession,
    Take,
    analysis_source,
    current_config,
    drop_prefetch,
    events_script,
    left,
    media_dir,
    send,
    send_aside,
    send_error,
    send_status,
    session_of,
)

GRAPH_FAILED = tr("Audio visualization failed.")
NO_RECORDING = tr("No voice recording is active.")
RECORDING_ELSEWHERE = tr("A recording is running in another window. Stop it there first.")
MICROPHONE_LOST = tr("The microphone stopped by itself. What it recorded until then is kept.")
# What a graph event carries of the engine's analyze result (F-GRA-01).
GRAPH_FIELDS = ("duration_ms", "pitch_min_hz", "pitch_max_hz", "times_ms", "pitch_hz", "intensity", "decoder")
TAKE_FIELDS = ("duration_ms", "pitch_min_hz", "pitch_max_hz", "times_ms", "pitch_hz")


def analyze(editor: Any, session: EditorSession, fs: FieldSession, requested: object) -> None:
    """Analyze the field's current file with the field's graph settings, checked (F-GRA-01, F-GRA-11).

    The engine keeps the analysis cache (F-GRA-10). The graph event is encoded on the reader thread: a long
    clip's series are hundreds of KB of JSON, too much for the main thread (P7). An analysis reads only, so it
    does not hold the editor's one-operation lock: the page locks its toolbar while the user waits, and drops
    a graph for a file its field no longer shows. A newer analysis of the field cancels the older one.
    """
    config = current_config()
    drop_prefetch(editor, fs)  # one already computing still ends in the engine's cache, where this request finds it
    if any(button["command"] == "record-voice" for button in toolbar_buttons(config)):
        recording.warm_up()  # Record needs a graph first
    event = {"type": "graph", "note": session.token, "ord": fs.ord, "file": fs.index, "filename": fs.current_filename}

    def done(editor: Any | None, error: dict[str, Any] | None) -> None:
        if editor is None or error is None or error.get("code") == CANCELLED:
            return
        message = str(error.get("message") or GRAPH_FAILED)
        send_error(editor, session.token, fs.ord, message, str(error.get("code") or AQE_GRAPH_ANALYSIS_FAILED))

    settings = graph_settings(config, requested)
    _request_series(editor, session, f"graph:{fs.ord}", analysis_source(fs), settings, (event, GRAPH_FIELDS), done)


def _request_series(
    editor: Any,
    session: EditorSession,
    key: str,
    path: Path,
    settings: GraphSettings,
    event: tuple[dict[str, Any], tuple[str, ...]],
    done: Callable[[Any | None, dict[str, Any] | None], None],
) -> None:
    """Analyze ``path`` and send the page ``event``: what it starts as, and the result's fields it carries.

    It is encoded on the reader thread. ``done`` runs once the page has it, with the editor (None: it moved on, and the
    page got nothing) and the engine's error, if any.
    """
    start, fields = event
    editor_ref = weakref.ref(editor)

    def encode(reply: dict[str, Any]) -> dict[str, Any]:  # reader thread
        result = reply.get("ok")
        if not isinstance(result, dict):
            return reply
        series = cast("GraphEvent | TakeEvent", {**start, **{name: result.get(name) for name in fields}})
        return {"script": events_script([series])}

    def answered(reply: dict[str, Any]) -> None:
        if session.requests.get(key) == request_id:
            session.requests.pop(key)
        editor = editor_ref()
        if editor is None or session_of(editor) is not session:
            done(None, None)
            return
        script = reply.get("script")
        if isinstance(script, str):
            editor.web.eval(script)
            done(editor, None)
        else:
            done(editor, reply.get("error", {}))

    params = {"path": str(path), "settings": settings}
    lane_key = f"{session.token}:{key}"
    request_id = runtime.client().request("analyze", params, callback=answered, key=lane_key, on_reply=encode)
    session.requests[key] = request_id


def record(editor: Any, session: EditorSession, fs: FieldSession, requested: object) -> None:
    """Record the user's voice until the page's Stop (F-REC-01, F-REC-02); the editor stays busy until its pitch is
    drawn."""
    if recording.active() is not None:  # for another editor
        send_status(editor, session.token, fs.ord, "info", RECORDING_ELSEWHERE)
        return
    editor_ref = weakref.ref(editor)
    path = media_dir() / recording.take_name(fs.current_filename)

    def heard(level: float) -> None:
        send(editor_ref(), {**running, "level": level})

    def wanted() -> bool:
        editor = editor_ref()
        if session_of(editor) is not session:
            return False
        if isinstance(editor, NewEditorNote) and editor.hidden:  # out of sight, with its Stop
            session.take = None
            send_status(editor, session.token, fs.ord, "info", "")
            return False
        return True

    def stop(minutes: int | None) -> None:
        editor = editor_ref()
        if session_of(editor) is session:
            why = "" if minutes is None else tr("The recording stopped by itself after {0} min.", minutes)
            stop_recording(editor, session, fs.ord, why)

    def lost() -> None:
        editor = editor_ref()
        if session_of(editor) is session:
            stop_recording(editor, session, fs.ord, MICROPHONE_LOST)

    from . import recording_question

    def window() -> Any:
        editor = editor_ref()
        return None if editor is None else editor.parentWindow

    reminder = recording_question.reminder(current_config(), window, stop)
    running: RecordingEvent = {"type": "recording", "note": session.token, "ord": fs.ord, "state": "recording"}
    try:
        started = recording.start(path, wanted, heard, lost, reminder)
    except recording.RecordingError as exc:
        send_error(editor, session.token, fs.ord, str(exc), AQE_RECORDING_FAILED)
        return
    take = session.take = Take(fs.ord, graph_settings(current_config(), requested), started)

    def begin() -> None:
        editor = editor_ref()
        if session_of(editor) is session and session.take is take:  # not closed, failed or given up by now
            send(editor, running)

    assert mw is not None
    # Only now, as what is said before is not part of the take.
    mw.progress.single_shot(int(recording.LEAD_IN_S * 1000), begin, False)


def stop_recording(editor: Any, session: EditorSession, ord_: int, why: str = "") -> None:
    """End the recording and draw it; the status then says ``why``, when it was not the user."""
    take = session.take
    if take is None or take.ord != ord_:
        send_error(editor, session.token, ord_, NO_RECORDING, AQE_RECORDING_FAILED)
        return
    editor_ref = weakref.ref(editor)

    def done(error: str | None) -> None:
        editor = editor_ref()
        if editor is None or session_of(editor) is not session:
            take.recording.cancel()
        elif error is not None:
            _drop_take(editor, session, take, error)
        else:
            send(editor, {"type": "recording", "note": session.token, "ord": ord_, "state": "analyzing"})
            _analyze_take(editor, session, take, why)

    take.recording.stop(done)


def drop_recording(editor: Any, session: EditorSession, ord_: int) -> None:
    """End a recording that the page knows nothing of, so that nobody could stop it."""
    take = session.take
    if take is not None and take.ord == ord_:
        session.take = None
        take.recording.cancel()
        send_status(editor, session.token, ord_, "info", STOPPED)


def _drop_take(editor: Any, session: EditorSession, take: Take, error: str) -> None:
    session.take = None
    take.recording.cancel()
    send_error(editor, session.token, take.ord, error, AQE_RECORDING_FAILED)


def _analyze_take(editor: Any, session: EditorSession, take: Take, why: str) -> None:
    """Find the take's pitch as the field's graph found the clip's, to draw over it (F-REC-03, F-GRA-02)."""
    path = take.recording.path
    event = {"type": "take", "note": session.token, "ord": take.ord, "filename": path.name}

    def done(editor: Any | None, error: dict[str, Any] | None) -> None:
        if editor is None:
            take.recording.cancel()  # nobody will hear it
            return
        if error is not None:
            text, length = str(error.get("message") or GRAPH_FAILED), recording.length_ms(path)
            if not length:
                _drop_take(editor, session, take, text)
                return
            # What was said stays, to be heard, without a line.
            none: dict[str, Any] = {"pitch_min_hz": None, "pitch_max_hz": None, "times_ms": [], "pitch_hz": []}
            send(editor, cast("TakeEvent", {**event, "duration_ms": length, **none}))
            send_error(editor, session.token, take.ord, text, AQE_RECORDING_FAILED)
        session.take = None
        session.takes.setdefault(take.ord, {})[path.name] = path
        if not session.recorded:  # closing the window leaves the note as well, and no hook of Anki's tells
            editor.web.destroyed.connect(lambda _web, recorded=session.recorded: left(recorded))
        session.recorded.add(path.name)
        if why:
            send_aside(editor, session.token, take.ord, why)

    _request_series(editor, session, f"take:{take.ord}", path, take.settings, (event, TAKE_FIELDS), done)
