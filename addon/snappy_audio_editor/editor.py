"""Editor glue: note-load hook, bridge commands and applying engine results (SPEC §5.2, §5.5)."""

from __future__ import annotations

import itertools
import json
import logging
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import runtime
from .editor_mount import audio_fields, bootstrap_js
from .errors import AQE_AUDIO_PROCESSING_FAILED, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING
from .field_session import FieldSession, normalize_history_size
from .operations import (
    EDIT_OPS,
    EditConfig,
    make_output_stem,
    operation_summary,
    processing_status,
    render_params,
)
from .sound_refs import replace_sound_reference, select_first_sound_reference

if TYPE_CHECKING:
    from .contracts import BridgeEvent, FieldEvent, HistoryEvent, StatusKind

log = logging.getLogger(__name__)
_tokens = itertools.count(1)

STILL_PROCESSING = "Still processing. Please wait."
NOTHING_TO = {"undo": "Nothing to undo.", "redo": "Nothing to redo."}
HISTORY_ITEM_UNAVAILABLE = "That history item is no longer available."


class EditorSession:
    """What the editor currently shows: one note load, identified by its token."""

    __slots__ = ("fields", "requests", "token")

    def __init__(self, token: str, fields: dict[int, FieldSession]) -> None:
        self.token = token
        self.fields = fields
        self.requests: dict[int, int] = {}


SESSIONS: weakref.WeakKeyDictionary[Any, EditorSession] = weakref.WeakKeyDictionary()


def _config() -> dict[str, Any]:
    assert mw is not None
    return mw.addonManager.getConfig(__name__) or {}


def on_will_load_note(js: str, note: Any, editor: Any) -> str:
    previous = SESSIONS.get(editor)
    if previous is not None and previous.requests and runtime._client is not None:
        for request_id in previous.requests.values():
            runtime._client.cancel(request_id)
    note_id = int(getattr(note, "id", 0) or 0)
    found = audio_fields(list(note.fields))
    token = str(next(_tokens))
    SESSIONS[editor] = EditorSession(
        token, {item["ord"]: FieldSession(note_id, item["ord"], item["filename"]) for item in found}
    )
    data: dict[str, Any] = {"note": token, "fields": found}
    if runtime.TEST_MODE:
        data["test"] = True
    return f"{js}\n{bootstrap_js(data, runtime.web_url('editor-core.js'))}"


def _send(editor: Any, *events: BridgeEvent) -> None:
    calls = "".join(f"__snappy.receive({json.dumps(event, ensure_ascii=False)});" for event in events)
    editor.web.eval(f"if(window.__snappy){{{calls}}}")


def _history_event(token: str, fs: FieldSession) -> HistoryEvent:
    undo, redo = fs.menus()
    return {"type": "history", "note": token, "ord": fs.ord, "undo": undo, "redo": redo}


def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    from aqt.editor import Editor

    if not isinstance(context, Editor):
        return handled
    try:
        command = json.loads(message[len("snappy:") :])
    except ValueError:
        return (True, None)
    session = SESSIONS.get(context)
    if session is None or not isinstance(command, dict) or command.get("note") != session.token:
        return (True, None)
    fs = session.fields.get(command.get("ord"))  # type: ignore[arg-type]
    if fs is None:
        return (True, None)
    if command.get("cmd") == "edit" and command.get("op") in EDIT_OPS:
        _start_edit(context, session, fs, command["op"])
    elif command.get("cmd") == "history":
        _history(context, session, fs, command.get("direction"), command.get("steps"))
    return (True, None)


def _history(editor: Any, session: EditorSession, fs: FieldSession, direction: object, steps: object) -> None:
    """Undo or redo ``steps`` entries of this file's history (F-HIS-01, F-TB-19); the jump is validated here."""
    fs.history_size = normalize_history_size(_config().get("editor_history_size"))
    token = session.token
    if fs.busy:
        _send_status(editor, token, fs.ord, "processing", STILL_PROCESSING)
        return
    if (
        direction not in NOTHING_TO
        or not isinstance(steps, int)
        or isinstance(steps, bool)
        or not 1 <= steps <= fs.history_size
    ):
        _send_status(editor, token, fs.ord, "info", HISTORY_ITEM_UNAVAILABLE)
        return
    old_html = editor.note.fields[fs.ord]
    selection = select_first_sound_reference(old_html)
    if selection.selected is None:
        _send_error(editor, token, fs.ord, "The field no longer has audio.", AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        return
    text = fs.jump(str(direction), steps)
    if text is None:
        reason = NOTHING_TO[str(direction)] if steps == 1 else HISTORY_ITEM_UNAVAILABLE
        _send_status(editor, token, fs.ord, "info", reason)
        return
    _show_file(editor, fs, token, replace_sound_reference(old_html, selection.selected, fs.current_filename), text)


def _start_edit(editor: Any, session: EditorSession, fs: FieldSession, op: str) -> None:
    """Re-render the base file with the accumulated state after ``op`` (F-OPS-05)."""
    assert mw is not None and mw.col is not None
    config = _config()
    edit_config = EditConfig.from_config(config)
    generation = fs.begin_edit(fs.state.apply(op, edit_config))
    source = Path(mw.col.media.dir()) / fs.base_filename
    if not source.is_file():
        fs.abandon(generation)
        _send(
            editor,
            {
                "type": "status",
                "note": session.token,
                "ord": fs.ord,
                "kind": "error",
                "text": f"Audio file not found: {fs.base_filename}",
                "code": AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
            },
        )
        return
    output_format = config.get("output_format", "source")
    params = render_params(
        str(source),
        str(runtime.output_dir()),
        make_output_stem(fs.base_filename, output_format),
        fs._pending[generation],
        output_format,
    )
    editor_ref = weakref.ref(editor)
    token = session.token
    show_commands = bool(config.get("show_ffmpeg_commands", False))

    def done(reply: dict[str, Any]) -> None:
        _on_render_done(editor_ref, token, fs.ord, generation, reply, operation_summary(op, edit_config))

    def progress(update: dict[str, Any]) -> None:
        argv = update.get("ffmpeg_equivalent")
        editor = editor_ref()
        if argv is None or editor is None or _current_field(editor_ref, token, fs.ord, generation) is None:
            return
        text, title = processing_status(argv, show_commands=show_commands)
        _send(
            editor, {"type": "status", "note": token, "ord": fs.ord, "kind": "processing", "text": text, "title": title}
        )

    media = mw.col.media
    session.requests[fs.ord] = runtime.client().request(
        "render",
        params,
        key=fs.key,
        callback=done,
        on_reply=lambda reply: _add_to_media(reply, fs, generation, media),
        on_progress=progress,
    )


def _current_field(editor_ref: weakref.ref[Any], token: str, ord_: int, generation: int) -> FieldSession | None:
    """The field this job was for, or None if the editor closed or moved on (F-UX-04, F-OPS-22)."""
    editor = editor_ref()
    session = SESSIONS.get(editor) if editor is not None else None
    if editor is None or session is None or session.token != token or editor.note is None:
        return None
    fs = session.fields.get(ord_)
    return fs if fs is not None and fs.is_current(generation) else None


def _send_error(editor: Any, token: str, ord_: int, text: str, code: str) -> None:
    _send(editor, {"type": "status", "note": token, "ord": ord_, "kind": "error", "text": text, "code": code})


def _send_status(editor: Any, token: str, ord_: int, kind: StatusKind, text: str) -> None:
    _send(editor, {"type": "status", "note": token, "ord": ord_, "kind": kind, "text": text})


def _add_to_media(reply: dict[str, Any], fs: FieldSession, generation: int, media: Any) -> dict[str, Any]:
    """On the engine reader thread: copy the result into the collection's media (disk I/O, P7).

    A job that is already stale writes nothing (F-OPS-22). The temporary output is always removed.
    """
    if "ok" not in reply:
        return reply
    output = Path(reply["ok"]["output"])
    try:
        return {**reply, "media": media.add_file(str(output)) if fs.is_current(generation) else None}
    finally:
        output.unlink(missing_ok=True)


def _trash(name: str | None) -> None:
    if name is not None and mw is not None and mw.col is not None:
        media = mw.col.media
        mw.taskman.run_in_background(lambda: media.trash_files([name]))


def _on_render_done(
    editor_ref: weakref.ref[Any], token: str, ord_: int, generation: int, reply: dict[str, Any], summary: str
) -> None:
    editor = editor_ref()
    session = SESSIONS.get(editor) if editor is not None else None
    if session is not None and session.token == token:
        session.requests.pop(ord_, None)
    fs = _current_field(editor_ref, token, ord_, generation)
    if fs is None or editor is None:
        _trash(reply.get("media"))  # moved on while the file was copied: take it back out
        return  # dropped silently (F-UX-04, F-OPS-22)
    if "ok" not in reply:
        fs.abandon(generation)
        error = reply.get("error", {})
        _send_error(
            editor,
            token,
            ord_,
            str(error.get("message", "Audio processing failed.")),
            str(error.get("code", AQE_AUDIO_PROCESSING_FAILED)),
        )
        return
    _apply_output(editor, fs, generation, reply["media"], token, summary)


def _apply_output(editor: Any, fs: FieldSession, generation: int, name: str, token: str, summary: str) -> None:
    old_html = editor.note.fields[fs.ord]
    selection = select_first_sound_reference(old_html)
    if selection.selected is None:
        fs.abandon(generation)
        _send_error(editor, token, fs.ord, "The field no longer has audio.", AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        _trash(name)
        return
    fs.finish(generation, name, summary)
    _show_file(editor, fs, token, replace_sound_reference(old_html, selection.selected, name), summary)


def _show_file(editor: Any, fs: FieldSession, token: str, new_html: str, text: str) -> None:
    """Put ``fs.current_filename`` in the field and the page, with ``text`` as status and the new history."""
    assert mw is not None and mw.col is not None
    editor.note.fields[fs.ord] = new_html
    # setFields only changes the stores whose content differs: just this field. Anki then
    # saves the note through its own debounced "key" command, as when the user types.
    media = mw.col.media
    names = list(editor.note.keys())
    values = [media.escape_media_filenames(value) for value in editor.note.fields]
    editor.web.eval(f"setFields({json.dumps(names)},{json.dumps(values)})")
    name = fs.current_filename
    field: FieldEvent = {
        "type": "field",
        "note": token,
        "ord": fs.ord,
        "filename": name,
        "html": new_html,
        "text": text,
    }
    _send(editor, field, _history_event(token, fs))
