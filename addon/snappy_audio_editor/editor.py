"""Editor glue: note-load hook, bridge commands and applying engine results (SPEC §5.2, §5.5)."""

from __future__ import annotations

import itertools
import json
import logging
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aqt import mw

from . import runtime
from .contracts import BridgeEvent
from .editor_mount import audio_fields, bootstrap_js
from .errors import AQE_AUDIO_PROCESSING_FAILED, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING
from .field_session import FieldSession
from .operations import SpeedConfig, faster_summary, make_output_stem, render_params
from .sound_refs import replace_sound_reference, select_first_sound_reference

log = logging.getLogger(__name__)
_tokens = itertools.count(1)


@dataclass
class EditorSession:
    """What the editor currently shows: one note load, identified by its token."""

    token: str
    fields: dict[int, FieldSession]
    requests: dict[int, int] = field(default_factory=dict)


SESSIONS: weakref.WeakKeyDictionary[Any, EditorSession] = weakref.WeakKeyDictionary()


def _config() -> dict[str, Any]:
    assert mw is not None
    return mw.addonManager.getConfig(__name__) or {}


@runtime.main_thread_work("editor_will_load_note")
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


def _send(editor: Any, event: BridgeEvent) -> None:
    editor.web.eval(f"window.__snappy&&__snappy.receive({json.dumps(event, ensure_ascii=False)})")


@runtime.main_thread_work("bridge")
def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    from aqt.editor import Editor

    if not isinstance(context, Editor):
        return handled
    try:
        command = json.loads(message[len("snappy:") :])
    except ValueError:
        return (True, None)
    session = SESSIONS.get(context)
    if (
        session is None
        or not isinstance(command, dict)
        or command.get("cmd") != "edit"
        or command.get("op") != "faster"
        or command.get("note") != session.token
    ):
        return (True, None)
    fs = session.fields.get(command.get("ord"))  # type: ignore[arg-type]
    if fs is not None:
        _start_faster(context, session, fs)
    return (True, None)


def _start_faster(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    assert mw is not None and mw.col is not None
    config = _config()
    speed = SpeedConfig.from_config(config)
    generation = fs.begin_edit(fs.state.faster(speed))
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

    def done(reply: dict[str, Any]) -> None:
        _on_render_done(editor_ref, token, fs.ord, generation, reply, faster_summary(speed))

    session.requests[fs.ord] = runtime.client().request("render", params, key=fs.key, callback=done)


def _on_render_done(
    editor_ref: weakref.ref[Any], token: str, ord_: int, generation: int, reply: dict[str, Any], summary: str
) -> None:
    output = Path(reply["ok"]["output"]) if "ok" in reply else None
    try:
        editor = editor_ref()
        session = SESSIONS.get(editor) if editor is not None else None
        if editor is None or session is None or session.token != token or editor.note is None:
            return  # closed editor or another note: drop silently (F-UX-04, F-OPS-22)
        session.requests.pop(ord_, None)
        fs = session.fields.get(ord_)
        if fs is None or not fs.is_current(generation):
            return
        if output is None:
            fs.abandon(generation)
            error = reply.get("error", {})
            _send(
                editor,
                {
                    "type": "status",
                    "note": token,
                    "ord": ord_,
                    "kind": "error",
                    "text": str(error.get("message", "Audio processing failed.")),
                    "code": str(error.get("code", AQE_AUDIO_PROCESSING_FAILED)),
                },
            )
            return
        _apply_output(editor, fs, generation, output, token, summary)
    finally:
        if output is not None:
            output.unlink(missing_ok=True)


def _apply_output(editor: Any, fs: FieldSession, generation: int, output: Path, token: str, summary: str) -> None:
    assert mw is not None and mw.col is not None
    old_html = editor.note.fields[fs.ord]
    selection = select_first_sound_reference(old_html)
    if selection.selected is None:
        fs.abandon(generation)
        _send(
            editor,
            {
                "type": "status",
                "note": token,
                "ord": fs.ord,
                "kind": "error",
                "text": "The field no longer has audio.",
                "code": AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
            },
        )
        return
    name = mw.col.media.add_file(str(output))
    new_html = replace_sound_reference(old_html, selection.selected, name)
    editor.note.fields[fs.ord] = new_html
    fs.finish(generation, name)
    # setFields only changes the stores whose content differs: just this field. Anki then
    # saves the note through its own debounced "key" command, as when the user types.
    media = mw.col.media
    names = list(editor.note.keys())
    values = [media.escape_media_filenames(value) for value in editor.note.fields]
    editor.web.eval(f"setFields({json.dumps(names)},{json.dumps(values)})")
    _send(editor, {"type": "field", "note": token, "ord": fs.ord, "filename": name, "html": new_html, "text": summary})
