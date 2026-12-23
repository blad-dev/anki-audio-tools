"""Editor glue: note-load hook, bridge commands and applying engine results (SPEC §5.2, §5.5)."""

from __future__ import annotations

import itertools
import json
import logging
import threading
import time
import weakref
from collections.abc import Callable
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from anki.utils import int_version
from aqt import mw

from . import file_reveal, file_sharing, new_editor, recording, recordings_offer, reviewer, runtime, shortcuts
from .contracts import CONVERT_FORMAT_VALUES, NEURAL_MODEL_VALUES, SHARE_TARGET_VALUES
from .editor_mount import PLAY_KEYS, audio_fields, bootstrap_js, marker_settings, play_settings, play_value
from .errors import (
    AQE_AUDIO_PROCESSING_FAILED,
    AQE_FILE_REVEAL_FAILED,
    AQE_GRAPH_ANALYSIS_FAILED,
    AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
    AQE_MEDIA_REFERENCED_AUDIO_MISSING,
    AQE_PERSISTENT_UNDO_UNAVAILABLE,
    AQE_RECORDING_FAILED,
    AQE_SETTINGS_INVALID_PAYLOAD,
    AQE_SHARE_FAILED,
    SUPPORT_REPORT_HINT,
)
from .field_session import FieldSession, follow_files, normalize_history_size
from .graph_prefetch import GraphPrefetch
from .jobs import uses_model, with_parameters
from .l10n import tr
from .models import HOLDERS, ModelKeeper
from .operations import (
    EDIT_OPS,
    PAUSE_KEYS,
    EditConfig,
    EditState,
    already_in_format,
    compress_params,
    compress_summary,
    convert_params,
    convert_summary,
    denoise_label,
    denoise_params,
    denoise_summary,
    format_label,
    loudness_params,
    make_output_stem,
    operation_summary,
    pitch_hum_params,
    pitch_hum_summary,
    processing_status,
    region_params,
    region_summary,
    render_params,
    share_status,
    shorten_pauses_params,
    shorten_pauses_summary,
    source_info_text,
)
from .pause_artifacts import new_run
from .persistent_undo import Edit, Row, Target, restored_field_html, state_from_json
from .presets import preset_by_id, preset_options, run_steps
from .review_targets import renumbered
from .sound_refs import (
    SoundReference,
    add_sound,
    insert_sound_after,
    replace_sound_reference,
    supported_sound_references,
    without_last_sound,
)
from .stand_in import StandIn
from .text_size import size_percent
from .toolbar import LIMIT, graph_settings, pause_settings, quick_settings, quick_value, toolbar_buttons

if TYPE_CHECKING:
    from collections.abc import Generator

    from .contracts import (
        BridgeEvent,
        Copied,
        DrawEvent,
        FieldEvent,
        GraphEvent,
        GraphSettings,
        HistoryEvent,
        MountField,
        RecordingEvent,
        SourceEvent,
        StatusKind,
        TakeEvent,
    )

log = logging.getLogger(__name__)
_tokens = itertools.count(1)

STILL_PROCESSING = tr("Still processing. Please wait.")
NOTHING_TO = {"undo": tr("Nothing to undo."), "redo": tr("Nothing to redo.")}
HISTORY_ITEM_UNAVAILABLE = tr("That history item is no longer available.")
PERSISTENT_UNDO_UNAVAILABLE = tr(
    "Persistent undo is unavailable because this Anki build does not provide SQLite support."
)
EMPTY_UNDO_LABEL = tr("Previous edit")
NO_AUDIO = tr("No [sound:...] reference found in the current field.")
SPLIT_DEFAULTS_SAVED = tr("Saved quick settings as defaults.")
STOPPED = tr("Stopped. The note is as it was.")
OPENED, CLOSED = tr("Opened settings."), tr("Closed settings.")
SPLIT_DEFAULTS_INVALID = tr("Could not save those quick settings.")
GRAPH_STALE = tr("The selected graph no longer matches the current audio.")
RECOVERY_STALE = tr("The audio changed before conversion. Try playing it again, then convert the current file.")
FILE_GONE = tr("This audio file is no longer in the field.")
REFERENCED_AUDIO_MISSING = tr("The referenced audio file was not found in Anki's media folder.")
SHARE_INVALID_TARGET = tr("Unsupported share target.")
SOURCE_INFO_FAILED = tr("Could not inspect source info.")
COMMAND_FAILED = tr("Audio processing failed.")
GRAPH_FAILED = tr("Audio visualization failed.")
PRESET_NO_CHANGES = tr("Preset made no changes.")
NO_RECORDING = tr("No voice recording is active.")
CANCELLED = "AQE-ENGINE-CANCELLED"
PROCESSING_LABEL = tr("Processing with ffmpeg")
SETTINGS_RETRY_MS = 300
TYPING_S = 1.5  # the page says so every 0.5 s at most, and Anki saves 0.6 s after the last key
COMMANDS = frozenset(
    {
        "edit",
        "history",
        "defaults",
        "convert",
        "reveal",
        "share",
        "compress",
        "source-info",
        "analyze",
        "region",
        "loudness",
        "copy-file",
        "remove-copy",
        "denoise",
        "remove-pauses",
        "pitch-hum",
        "preset",
        "warm",
        "record",
        "record-stop",
        "stop",
        "remove-take",
        "settings",
    }
)
# What a graph event carries of the engine's analyze result (F-GRA-01).
GRAPH_FIELDS = ("duration_ms", "pitch_min_hz", "pitch_max_hz", "times_ms", "pitch_hz", "intensity", "decoder")
TAKE_FIELDS = ("duration_ms", "pitch_min_hz", "pitch_max_hz", "times_ms", "pitch_hz")
# CompressCommand's fields and the quick settings they come from (F-TB-12)
COMPRESS_FIELDS = {
    "mode": "size_reduction_mode",
    "bitrate_kbps": "size_reduction_bitrate_kbps",
    "sample_rate_hz": "size_reduction_sample_rate_hz",
    "channels": "size_reduction_channels",
}


class Take(NamedTuple):
    """A recording of the user's voice for a field's graph, until its pitch is on the page (F-REC-01)."""

    ord: int
    settings: GraphSettings
    recording: recording.Recording


class EditorSession:
    """What the editor currently shows: one note load, identified by its token."""

    __slots__ = (
        "copies",
        "fields",
        "lost",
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
        self.restoring = False  # a persistent undo is being checked on the worker thread
        self.sharing = False  # an upload runs on a worker thread (F-TB-09)
        self.take: Take | None = None  # being recorded, written or analyzed
        self.takes: dict[int, dict[str, Path]] = {}  # each field's finished ones, by file name
        self.recorded: set[str] = set()  # the files the user recorded on this note (SPEC C27)
        # Each field's changes the page has not made yet: the files it had before, and the HTML it gets.
        self.unseen: dict[int, list[tuple[list[str], str]]] = {}
        self.typed_at = float("-inf")  # when the page last said that the user types

    @property
    def busy(self) -> bool:
        """One operation at a time in the whole editor (F-OPS-22)."""
        files = (fs for each in self.fields.values() for fs in each)
        return self.restoring or self.sharing or self.take is not None or any(fs.busy for fs in files)


SESSIONS: weakref.WeakKeyDictionary[Any, EditorSession] = weakref.WeakKeyDictionary()
# The play, toolbar and quick settings each editor page holds, as sent (SPEC §5.3).
PAGE_CONFIG: weakref.WeakKeyDictionary[Any, str] = weakref.WeakKeyDictionary()
_WATCHED: weakref.WeakSet[Any] = weakref.WeakSet()
# The editors whose page knows that the engine cannot work yet.
_TOLD: weakref.WeakSet[Any] = weakref.WeakSet()
_keeper: ModelKeeper | None = None
_PREFETCHES: weakref.WeakKeyDictionary[Any, GraphPrefetch] = weakref.WeakKeyDictionary()


def _session(editor: Any) -> EditorSession | None:
    """What ``editor`` shows; None once it has let go of its note or its window has closed. Results and commands
    still under way then find neither a note nor a page."""
    if editor is None or editor.note is None or editor.web is None:
        return None
    return SESSIONS.get(editor)


def _config() -> dict[str, Any]:
    return runtime.config()


def _let_go(editor: Any) -> None:
    """Cancel what still runs for the note ``editor`` showed."""
    previous = SESSIONS.get(editor)
    if previous is not None:
        for files in previous.fields.values():
            for fs in files:
                fs.cancel()  # a result already back is neither copied into media nor shown (F-OPS-22)
        if previous.take is not None:
            previous.take.recording.cancel()
        if previous.requests and runtime._client is not None:
            for request_id in previous.requests.values():
                runtime._client.cancel(request_id)
    if editor in _PREFETCHES:
        _PREFETCHES[editor].clear()


def _same_note(one: Any, other: Any) -> bool:
    return one is other or bool(getattr(one, "id", 0) and one.id == getattr(other, "id", 0))


def _left(recorded: set[str], window: Any = None) -> None:
    """The user has left a note: what becomes of their recordings there (SPEC C27)."""
    if recorded:
        recordings_offer.offer(set(recorded), window)
        recorded.clear()  # also for the window's end


def close(editor: Any) -> None:
    """``editor`` shows no note any more; its page takes the toolbars away."""
    if editor in SESSIONS:
        _let_go(editor)
        _left(SESSIONS.pop(editor).recorded, getattr(editor, "parentWindow", None))
        shortcuts.remove(editor)
        editor.web.eval(bootstrap_js({"note": "", "fields": []}, ""))


def on_will_load_note(js: str, note: Any, editor: Any) -> str:
    _token, mount = open_note(editor, note, audio_fields(list(note.fields)))
    return f"{js}\n{mount}"


def open_note(
    editor: Any, note: Any, found: list[MountField], kept: dict[int, list[FieldSession]] | None = None
) -> tuple[str, str]:
    """Start a session on ``note``'s audio fields ``found``: its token, and the script that shows it on the page.
    ``kept``: the files' sessions so far, to go on with."""
    _let_go(editor)
    previous = SESSIONS.get(editor)
    note_id = int(getattr(note, "id", 0) or 0)
    token = str(next(_tokens))
    fields = kept or {
        item["ord"]: [FieldSession(note_id, item["ord"], name, index) for index, name in enumerate(item["files"])]
        for item in found
    }
    session = SESSIONS[editor] = EditorSession(token, fields, note)
    if previous is not None and previous.recorded:
        if _same_note(previous.note, note):
            session.recorded = previous.recorded
        else:
            _left(previous.recorded, getattr(editor, "parentWindow", None))
    config = _config() if found else {}
    if note_id > 0:
        history_size = normalize_history_size(config.get("editor_history_size"))
        for files in session.fields.values():
            for fs in files:
                fs.history_size = history_size
                _load_persistent(editor, token, fs)
    page_config: dict[str, Any] | None = None
    if found:
        presets = preset_options(config)
        toolbar = [item for item in toolbar_buttons(config) if item["command"] != "preset" or presets]  # F-TB-04
        page_config = {
            "play": play_settings(config),
            "toolbar": toolbar,
            "quick": quick_settings(config),
            **marker_settings(config),
            "names": list(note.keys()),
            "keys": shortcuts.shortcuts(config),
            "size": size_percent(config) / 100,
        }
        if presets:
            page_config["presets"] = presets
        if bool(config.get("show_graph_by_default", False)):
            page_config["graph"] = True
        if runtime.TEST_MODE:
            page_config["test"] = True
        key = json.dumps(page_config, sort_keys=True)
        if PAGE_CONFIG.get(editor) == key:
            page_config = None
        else:
            _watch_page(editor)
            PAGE_CONFIG[editor] = key
            shortcuts.remove(editor)
        if not shortcuts.installed(editor):
            shortcuts.install(editor, config)
        _prefetch(editor, config, [fs for files in fields.values() for fs in files])
    data = {"note": token, "fields": found}
    mount = bootstrap_js(data, runtime.web_url("editor-core.js"), page_config)
    if (note := runtime.engine_note()) and found:
        mount += "\n" + _events_script([{"type": "engine", "text": note}])
        _TOLD.add(editor)
    if page_config is not None and runtime.TEST_MODE:
        mount = (Path(__file__).parent / "web" / "editor-test.js").read_text(encoding="utf-8") + "\n" + mount
    return token, mount


def _open_settings(editor: Any, session: EditorSession, ord_: int) -> None:
    """Open Settings (F-TB-20); once they are saved, this editor shows its note with them."""
    from .settings_dialog import open_settings

    editor_ref = weakref.ref(editor)

    def closed(saved: bool) -> None:
        editor = editor_ref()
        session = _session(editor)
        if editor is None or session is None or not session.fields:
            return  # another note by now, without audio
        if saved and session.busy:  # with the new settings once that is done; nothing is taken from under it
            _later(SETTINGS_RETRY_MS, lambda: closed(saved))
            return
        if saved:
            session = _show_settings(editor, session)
        _send_status(editor, session.token, ord_ if ord_ in session.fields else min(session.fields), "info", CLOSED)

    open_settings(closed)
    _send_status(editor, session.token, ord_, "info", OPENED)


def _show_settings(editor: Any, session: EditorSession) -> EditorSession:
    """Show the same note with the settings just saved; every file keeps its history."""
    for ord_ in list(session.fields):
        _follow(editor, session, ord_)
    found: list[MountField] = [
        {"ord": ord_, "files": [fs.current_filename for fs in files]} for ord_, files in session.fields.items()
    ]
    token, script = open_note(editor, editor.note, found, session.fields)
    editor.web.eval(f"{renumbered(session.token, token)}\n{script}")
    _send(editor, *(_history_event(token, fs) for files in session.fields.values() for fs in files))
    # A field whose audio the user removed stays without: its toolbar waits for the next clip.
    lost, session = session.lost, SESSIONS[editor]
    session.lost = lost
    _send(editor, *(_source_event(token, ord_, []) for ord_ in sorted(lost)))
    return session


def _later(ms: int, work: Callable[[], None]) -> None:
    assert mw is not None
    mw.progress.single_shot(ms, runtime.main_thread_work("editor_later")(work), False)


def _prefetch(editor: Any, config: dict[str, Any], files: list[FieldSession]) -> None:
    """Have the engine analyze these files once they have stayed shown, if the editor has a Graph button (P5).

    Every file of a field counts as shown: the page does not say which one its picker is on (SPEC C8).
    """
    if all(button["command"] != "graph" for button in toolbar_buttons(config)):
        return
    prefetch = _PREFETCHES.get(editor)
    if prefetch is None:
        prefetch = _PREFETCHES[editor] = _make_prefetch(editor)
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
        if editor is None or editor.note is None:
            prefetch.clear()  # the editor closed meanwhile
        else:
            prefetch.fire()

    qconnect(timer.timeout, fire)
    return prefetch


def _drop_prefetch(editor: Any, fs: FieldSession) -> None:
    """``fs``'s file is about to be replaced, was, or is being analyzed for the user."""
    prefetch = _PREFETCHES.get(editor)
    if prefetch is not None:
        prefetch.drop(str(analysis_source(fs)))


def _watch_page(editor: Any) -> None:
    """A reloaded editor page has lost its config, so the next note sends it again."""
    if editor in _WATCHED:
        return
    _WATCHED.add(editor)
    ref = weakref.ref(editor)

    def forget() -> None:
        alive = ref()
        if alive is not None:
            PAGE_CONFIG.pop(alive, None)

    editor.web.loadStarted.connect(forget)


def _send(editor: Any, *events: BridgeEvent) -> None:
    """Deliver ``events`` to the page; before editor-core.js has loaded they wait in __snappyE."""
    editor.web.eval(_events_script(events))


def on_engine_note(note: str) -> None:
    """The engine's download goes on, or it can work now (``note`` is empty)."""
    for editor in list(_TOLD) if not note else list(SESSIONS):
        if editor.web is not None:
            _send(editor, {"type": "engine", "text": note})
        if note:
            _TOLD.add(editor)
    if not note:
        _TOLD.clear()


def _events_script(events: tuple[BridgeEvent, ...] | list[BridgeEvent]) -> str:
    return (
        "(function(e){var w=window;if(w.__snappy)e.forEach(function(x){w.__snappy.receive(x)});"
        f"else(w.__snappyE=w.__snappyE||[]).push.apply(w.__snappyE,e)}})({json.dumps(events, ensure_ascii=False)})"
    )


def _history_event(token: str, fs: FieldSession) -> HistoryEvent:
    undo, redo = fs.menus()
    return {"type": "history", "note": token, "ord": fs.ord, "file": fs.index, "undo": undo, "redo": redo}


def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    from aqt.editor import Editor
    from aqt.reviewer import Reviewer

    if isinstance(context, Reviewer):
        context = reviewer.editor_of(context)
    elif not isinstance(context, Editor):
        context = new_editor.of(context)
        if context is None:
            return handled
    try:
        command = json.loads(message[len("snappy:") :])
    except ValueError:
        return (True, None)
    session = _session(context)
    if isinstance(command, dict) and command.get("cmd") == "page-error":
        runtime.page_error("editor", command)
        return (True, None)
    if isinstance(command, dict) and command.get("cmd") == "note" and isinstance(context, new_editor.NewEditorNote):
        context.told(command)
        return (True, None)
    if session is None or not isinstance(command, dict) or command.get("note") != session.token:
        return (True, None)
    if command.get("cmd") == "typing":
        session.typed_at = time.monotonic()
        return (True, None)
    log.debug("command: %s", message)
    _once_saved(context, lambda: _on_command(context, command))
    return (True, None)


def _once_saved(editor: Any, work: Callable[[], object]) -> None:
    """Do ``work`` once the page has saved what the user has just typed: an edit writes every field anew, and would
    take the text away. Nobody waits for the page unless somebody types."""
    session = _session(editor)
    typed = session is not None and time.monotonic() - session.typed_at < TYPING_S
    if isinstance(editor, StandIn):
        editor.when_current(work, typed=typed)
    elif typed:
        editor.call_after_note_saved(work, keepFocus=True)
    else:
        work()


def _on_command(context: Any, command: dict[str, Any]) -> None:
    session = _session(context)
    if session is None or command.get("note") != session.token:
        return  # another note by now
    ord_ = command.get("ord")
    if not _is_index(ord_) or ord_ not in session.fields or command.get("cmd") not in COMMANDS:
        return
    assert isinstance(ord_, int)
    try:
        _run_command(context, session, ord_, command)
    except Exception as error:  # an error of ours must not leave the toolbar locked
        log.exception("command %s failed", command["cmd"])
        text = tr("Audio processing failed. The note was not changed. ({0})", error)
        _send_error(context, session.token, ord_, text, AQE_AUDIO_PROCESSING_FAILED)


def _run_command(editor: Any, session: EditorSession, ord_: int, command: dict[str, Any]) -> None:
    index = command.get("file")
    if command["cmd"] == "defaults":
        _save_defaults(editor, session, ord_, command.get("values"))
        return
    if command["cmd"] == "settings":
        _open_settings(editor, session, ord_)
        return
    if command["cmd"] == "warm":
        _warm(command.get("model"))
        return
    if command["cmd"] == "record-stop":
        _stop_recording(editor, session, ord_)
        return
    if command["cmd"] == "stop":
        _stop(editor, session, ord_)
        return
    if command["cmd"] == "remove-take":
        path = session.takes.get(ord_, {}).pop(str(command.get("take")), None)
        if path is not None:
            session.recorded.discard(path.name)
            if not _in_note(editor, path.name):  # else it was copied into a field (SPEC C33)
                _trash(path.name)
        return
    if command["cmd"] == "remove-copy" and not session.busy:
        copied = command.get("copied")
        _once_saved(editor, lambda: _session(editor) is session and _remove_copy(editor, session, ord_, copied))
        return
    if not _is_index(index):
        return
    assert isinstance(index, int)
    if command["cmd"] == "source-info":
        fs = _picked(session.fields[ord_], index, command.get("name"))
        if fs is not None:
            _source_info(editor, session, fs)
        return
    if session.busy:
        _send_status(editor, session.token, ord_, "processing", STILL_PROCESSING)
        return
    count = len(session.fields[ord_])
    html = _follow(editor, session, ord_)
    if html is None:
        _send_error(editor, session.token, ord_, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        return
    fs = _picked(session.fields[ord_], index, command.get("name"), changed=len(session.fields[ord_]) != count)
    if fs is None:
        _send_error(editor, session.token, ord_, FILE_GONE, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        return
    _check_disk(editor, session, fs)
    if command["cmd"] == "edit" and command.get("op") in EDIT_OPS:
        _start_edit(editor, session, fs, command["op"], command.get("value"))
    elif command["cmd"] == "convert":
        _convert(editor, session, fs, command.get("format"), command.get("source"))
    elif command["cmd"] == "reveal":
        _reveal(editor, session, fs, _file_of(session, fs, command))
    elif command["cmd"] == "share":
        _share(editor, session, fs, _file_of(session, fs, command), command.get("target"))
    elif command["cmd"] == "compress":
        _compress(editor, session, fs, command)
    elif command["cmd"] == "loudness":
        _same_loudness(editor, session, fs)
    elif command["cmd"] == "copy-file":
        to, take = command.get("to"), command.get("take")
        _once_saved(editor, lambda: _session(editor) is session and _copy_file(editor, session, fs, to, take))
    elif command["cmd"] == "region":
        _delete_region(editor, session, fs, command)
    elif command["cmd"] == "denoise":
        _denoise(editor, session, fs, command.get("algorithm"), command.get("limit_db"))
    elif command["cmd"] == "remove-pauses":
        _shorten_pauses(editor, session, fs, command)
    elif command["cmd"] == "pitch-hum":
        _pitch_hum(editor, session, fs, command.get("mode"), command.get("settings"))
    elif command["cmd"] == "preset":
        _run_preset(editor, session, fs, command.get("id"))
    elif command["cmd"] == "history":
        _history(editor, session, fs, html, command.get("direction"), command.get("steps"))
    elif command["cmd"] == "analyze":
        _analyze(editor, session, fs, command.get("settings"))
    elif command["cmd"] == "record":
        _record(editor, session, fs, command.get("settings"))


def _stop(editor: Any, session: EditorSession, ord_: int) -> None:
    """End what the user waits for in the field (SPEC C32): its edit, whose result would be stale from now on, or its
    graph. Nothing, when it ended on its own meanwhile."""
    running = [fs for fs in session.fields[ord_] if fs.busy]
    graph = f"graph:{ord_}"
    if not running and (session.busy or graph not in session.requests):
        return
    for key in [fs.key for fs in running] or [graph]:
        if key in session.requests:
            runtime.client().cancel(session.requests.pop(key))
    for fs in running:
        fs.cancel()
    _send_status(editor, session.token, ord_, "info", STOPPED)


def _in_note(editor: Any, name: str) -> bool:
    return any(name == ref.filename for html in editor.note.fields for ref in supported_sound_references(html))


def _picked(files: list[FieldSession], index: int, name: object, *, changed: bool = False) -> FieldSession | None:
    """The file a command means: the one the page showed at ``index``, wherever it is by now. With another file in its
    place, that one, unless the field has more or fewer files than before (``changed``): then nobody knows."""
    same = [fs for fs in files if fs.current_filename == name]
    if same:
        return min(same, key=lambda fs: abs(fs.index - index))
    return files[index] if index < len(files) and (not changed or name is None) else None


def _is_index(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _mtime_ns(filename: str) -> int | None:
    try:
        return (_media_dir() / filename).stat().st_mtime_ns
    except OSError:
        return None


def on_field_changed_by_user(note: Any) -> None:
    """Anki stored a field the user changed (typing timer, or leaving the field): follow its audio file.

    While an operation runs nothing changes here; the check before the next command catches up.
    """
    for editor, session in list(SESSIONS.items()):
        if editor.note is not note or _session(editor) is not session:
            continue
        _drop_late_saves(note, session)
        if not session.busy:
            for ord_ in list(session.fields):
                _follow(editor, session, ord_)


def _drop_late_saves(note: Any, session: EditorSession) -> None:
    """The page saves a field 600 ms after it changed. The save of an edit that comes when the next one is in the note,
    but not in the page yet, is no change of the user's: the next edit stays, and the page saves it soon."""
    for ord_, changes in session.unseen.items():
        names = [ref.filename for ref in supported_sound_references(note.fields[ord_])]
        if any(names == before for before, _html in changes):
            note.fields[ord_] = changes[-1][1]


def _follow(editor: Any, session: EditorSession, ord_: int, *, shown: str | None = None) -> str | None:
    """The field's HTML once the session and the page follow its audio files; None if it has none.

    A file still in the field keeps its history wherever it moved; another file starts afresh (F-HIS-01, SPEC C8).
    The page learns about files changed by hand through a ``source`` event, which plays nothing, and then gets
    every file's history again. ``shown``: the field as we have just changed it, for its input.
    """
    html = editor.note.fields[ord_]
    names = [ref.filename for ref in supported_sound_references(html)]
    token = session.token
    if not names:
        if ord_ not in session.lost:
            session.lost.add(ord_)
            for fs in session.fields[ord_]:
                _drop_prefetch(editor, fs)
            _send(editor, _source_event(token, ord_, [], shown))
        if shown is not None:  # we took its last sound out: it is as before the copy, without a toolbar (SPEC C18)
            session.lost.discard(ord_)
            del session.fields[ord_]
        return None
    old = session.fields[ord_]
    if ord_ not in session.lost and [fs.current_filename for fs in old] == names:
        return html
    session.lost.discard(ord_)
    note_id, history_size = old[0].note_id, old[0].history_size

    def make(index: int, name: str) -> FieldSession:
        fs = FieldSession(note_id, ord_, name, index)
        fs.history_size = history_size
        return fs

    files = session.fields[ord_] = follow_files(old, names, make)
    for fs in old:
        if fs.current_filename not in names:
            _drop_prefetch(editor, fs)
    _prefetch(editor, _config(), files)
    _send(editor, _source_event(token, ord_, names, shown), *(_history_event(token, fs) for fs in files))
    if note_id > 0:
        for fs in files:
            if all(fs is not kept for kept in old):
                _load_persistent(editor, token, fs)
    return html


def _check_disk(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Before a command: the same file changed on disk resets its history (F-HIS-01)."""
    if fs.base_filename != fs.current_filename and _mtime_ns(fs.base_filename) is None:
        fs.rebase()  # the file its edits started from was deleted since, by Check Media for example
    if fs.sync(fs.current_filename, _mtime_ns(fs.current_filename)):
        _send(editor, _history_event(session.token, fs))
        if fs.note_id > 0:
            _load_persistent(editor, session.token, fs)


def _source_event(token: str, ord_: int, files: list[str], html: str | None = None) -> SourceEvent:
    event: SourceEvent = {"type": "source", "note": token, "ord": ord_, "files": files}
    if html is not None:
        event["html"] = html
    return event


def _reference(field_html: str, fs: FieldSession) -> SoundReference | None:
    """``fs``'s reference in the field, if the field still shows its file at its position (SPEC C8)."""
    refs = supported_sound_references(field_html)
    if fs.index < len(refs) and refs[fs.index].filename == fs.current_filename:
        return refs[fs.index]
    return None


def _history(
    editor: Any, session: EditorSession, fs: FieldSession, old_html: str, direction: object, steps: object
) -> None:
    """Undo or redo ``steps`` entries of this file's history (F-HIS-01, F-TB-19); the jump is validated here."""
    fs.history_size = normalize_history_size(_config().get("editor_history_size"))
    token = session.token
    if (
        direction not in NOTHING_TO
        or not isinstance(steps, int)
        or isinstance(steps, bool)
        or not 1 <= steps <= fs.history_size
    ):
        _send_status(editor, token, fs.ord, "info", HISTORY_ITEM_UNAVAILABLE)
        return
    reference = _reference(old_html, fs)
    assert reference is not None  # checked by _follow
    if direction == "undo" and not fs.undo:
        _restore_persistent(editor, session, fs, old_html, steps)
        return
    names = fs.names(str(direction), steps)
    if not names:
        reason = NOTHING_TO[str(direction)] if steps == 1 else HISTORY_ITEM_UNAVAILABLE
        _send_status(editor, token, fs.ord, "info", reason)
        return
    if _mtime_ns(names[-1]) is None:  # deleted since, by Check Media for example
        _send_error(editor, token, fs.ord, PERSISTENT_UNDO_UNAVAILABLE, AQE_PERSISTENT_UNDO_UNAVAILABLE)
        return
    _drop_prefetch(editor, fs)
    text = fs.jump(str(direction), steps)
    assert text is not None
    undone = direction == "undo"
    edits = [(new, old) if undone else (old, new) for old, new in itertools.pairwise(names)]
    target = Target(_media_dir(), fs.note_id, fs.ord, old_html, fs.index)
    runtime.persistent_undo().mark_edits(target, edits, undone=undone)
    _show_file(editor, fs, token, replace_sound_reference(old_html, reference, fs.current_filename), text)
    if not fs.undo:
        _load_persistent(editor, token, fs)  # back at the start of this session: older history may continue


def _media_dir() -> Path:
    assert mw is not None and mw.col is not None
    return Path(mw.col.media.dir())


def _field_for(editor_ref: weakref.ref[Any], token: str, fs: FieldSession, generation: int, html: str | None) -> Any:
    """The editor if it still shows this file as when the work started (F-UX-04), else None.

    With ``html``, the field must still be exactly that; without, it must still show ``fs.current_filename``.
    """
    editor = editor_ref()
    session = _session(editor)
    if (
        editor is None
        or session is None
        or session.token != token
        or all(fs is not each for each in session.fields.get(fs.ord, ()))
        or editor.note is None
        or fs.generation != generation
    ):
        return None
    field_html = editor.note.fields[fs.ord]
    if html is not None:
        return editor if field_html == html else None
    return editor if _reference(field_html, fs) is not None else None


def _load_persistent(editor: Any, token: str, fs: FieldSession) -> None:
    """Read the persistent undo chain for this field on the worker thread, then show it (F-HIS-02)."""
    html = editor.note.fields[fs.ord]
    editor_ref = weakref.ref(editor)
    generation = fs.generation

    def done(rows: list[Row] | None) -> None:
        editor = _field_for(editor_ref, token, fs, generation, None)
        if editor is None or fs.undo or fs.busy:
            return
        fs.persistent = [row.status_summary.strip() or EMPTY_UNDO_LABEL for row in rows or []]
        _send(editor, _history_event(token, fs))

    runtime.persistent_undo().chain(Target(_media_dir(), fs.note_id, fs.ord, html, fs.index), fs.history_size, done)


def _restore_persistent(editor: Any, session: EditorSession, fs: FieldSession, html: str, steps: int) -> None:
    """Undo ``steps`` rows of the persistent history; the worker checks the media fingerprints first."""
    editor_ref = weakref.ref(editor)
    generation = fs.generation
    token = session.token
    session.restoring = True

    def done(rows: list[Row] | None) -> None:
        _once_saved(editor_ref(), lambda: restore(rows))

    def restore(rows: list[Row] | None) -> None:
        session.restoring = False
        editor = _field_for(editor_ref, token, fs, generation, html)
        if editor is None:
            editor = _field_for(editor_ref, token, fs, generation, None)
            if editor is not None:  # the user typed around the audio meanwhile: the same on the field as it is now
                _restore_persistent(editor, session, fs, editor.note.fields[fs.ord], steps)
                return
            editor = editor_ref()
            if (now := _session(editor)) is not None and now.token == token:
                _send_status(editor, token, fs.ord, "info", HISTORY_ITEM_UNAVAILABLE)
            return
        if rows is None:
            _send_error(editor, token, fs.ord, PERSISTENT_UNDO_UNAVAILABLE, AQE_PERSISTENT_UNDO_UNAVAILABLE)
            return
        restored: str | None = html
        for row in rows[:steps]:
            restored = restored_field_html(restored, row) if restored is not None else None
        if len(rows) < steps or restored is None:
            _send_status(editor, token, fs.ord, "info", NOTHING_TO["undo"] if steps == 1 else HISTORY_ITEM_UNAVAILABLE)
            return
        row = rows[steps - 1]
        base_filename, state = state_from_json(row.old_state_json, row.old_filename)
        _drop_prefetch(editor, fs)
        text = fs.restore(row.old_filename, base_filename, state, row.status_summary)
        runtime.persistent_undo().mark_undone([undone.id for undone in rows[:steps]])
        _show_file(editor, fs, token, restored, text)
        _load_persistent(editor, token, fs)

    runtime.persistent_undo().chain(Target(_media_dir(), fs.note_id, fs.ord, html, fs.index), fs.history_size, done)


def _save_defaults(editor: Any, session: EditorSession, ord_: int, values: object) -> None:
    """Promote a field's quick settings to the defaults, all or none (F-SPL-04); the page's untouched fields
    follow (F-SPL-06)."""
    assert mw is not None
    checked: dict[str, object] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        checked[key] = play_value(key, value) if key in PLAY_KEYS else quick_value(key, value)
    if not checked or None in checked.values():
        _send_error(editor, session.token, ord_, SPLIT_DEFAULTS_INVALID, AQE_SETTINGS_INVALID_PAYLOAD)
        return
    config = {**_config(), **checked}
    mw.addonManager.writeConfig(__name__, config)
    if any(key.startswith("graph_") for key in checked):
        _prefetch(editor, config, [fs for files in session.fields.values() for fs in files])
    _send(
        editor,
        {
            "type": "defaults",
            "note": session.token,
            "ord": ord_,
            "quick": quick_settings(config),
            "play": play_settings(config),
        },
        {"type": "status", "note": session.token, "ord": ord_, "kind": "info", "text": SPLIT_DEFAULTS_SAVED},
    )


def _start_edit(editor: Any, session: EditorSession, fs: FieldSession, op: str, value: object = None) -> None:
    """Re-render the base file with the accumulated state after ``op`` (F-OPS-05), with the field's own step."""
    config = _config()
    edit_config = EditConfig.from_config(config).with_value(op, value)
    _render_state(editor, session, fs, fs.state.apply(op, edit_config), config, operation_summary(op, edit_config))


def _render_state(
    editor: Any, session: EditorSession, fs: FieldSession, state: EditState, config: dict[str, Any], summary: str
) -> None:
    """Render the base file with everything ``state`` has accumulated (F-OPS-05)."""
    output_format = config.get("output_format", "source")
    source, stem = str(_media_dir() / fs.base_filename), make_output_stem(fs.base_filename, output_format)
    output_dir = str(runtime.output_dir())
    params = render_params(source, output_dir, stem, state, output_format)
    if state.pauses is not None:
        pauses = pause_settings({**pause_settings(config), **dict(state.pauses)})
        try:
            run = str(new_run(runtime.artifact_root(), fs.base_filename))
        except ValueError as error:
            _send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
            return
        limit_db = int(quick_settings(config)["dpdfnet_attn_limit_db"])
        cut = shorten_pauses_params(source, output_dir, stem, pauses, config, run, datetime.now(), limit_db=limit_db)
        (step,) = cut["steps"]
        params["steps"].append(step)
        if step["preprocess_denoise"] or step["detector"] == "silero_vad":
            model_keeper().used()
    _render(editor, session, fs, fs.begin_edit(state), params, summary)
    if state.pauses is not None:
        runtime.clean_up_artifacts()


def _convert(editor: Any, session: EditorSession, fs: FieldSession, target: object, source: object) -> None:
    """Write the current file in another format; the result is the new base (F-TB-11, F-OPS-06, F-OPS-17).

    ``source`` comes from the page's Convert to MP3 offer (F-PLY-05): the file it could not play.
    """
    assert mw is not None and mw.col is not None
    if not isinstance(target, str) or target not in CONVERT_FORMAT_VALUES:
        return
    if source is not None and source != fs.current_filename:
        _send_status(editor, session.token, fs.ord, "error", RECOVERY_STALE)
        return
    label = already_in_format(fs.current_filename, target)
    if label is not None:
        _send_status(editor, session.token, fs.ord, "info", tr("Already in {0} format.", label))
        return
    current = Path(mw.col.media.dir()) / fs.current_filename
    params = convert_params(
        str(current), str(runtime.output_dir()), make_output_stem(fs.current_filename, target), target
    )
    label = tr("Converting to {0}", format_label(target))
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, convert_summary(target), label)


def _compress(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Compress the current file to MP3 with the field's level and caps; the result is the new base (F-TB-12,
    F-OPS-06, F-OPS-18). A value out of its setting falls back to the saved one, as the original's did."""
    assert mw is not None and mw.col is not None
    saved = quick_settings(_config())
    caps = {key: quick_value(key, command.get(field)) for field, key in COMPRESS_FIELDS.items()}
    caps = {key: saved[key] if value is None else value for key, value in caps.items()}  # type: ignore[literal-required]
    current = Path(mw.col.media.dir()) / fs.current_filename
    params = compress_params(
        str(current), str(runtime.output_dir()), make_output_stem(fs.current_filename, "mp3"), caps
    )
    summary = compress_summary(str(caps["size_reduction_mode"]))
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, tr("Compressing audio"))


def _same_loudness(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Make the current file as loud as every other one; the result is the new base (SPEC C17)."""
    output_format = _config().get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    source = str(_media_dir() / fs.current_filename)
    params = loudness_params(source, str(runtime.output_dir()), stem, output_format)
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, tr("Set to the same loudness."), tr("Measuring loudness"))


def _delete_region(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Cut the graph's selection out of the current file, or everything else; the result is the new base (F-TB-18,
    F-OPS-06, F-OPS-21). The engine refuses a selection that leaves nothing or changes nothing."""
    assert mw is not None and mw.col is not None
    start_ms, end_ms, keep = command.get("start_ms"), command.get("end_ms"), command.get("keep")
    if not _is_index(start_ms) or not _is_index(end_ms) or not isinstance(keep, bool):
        return
    assert isinstance(start_ms, int) and isinstance(end_ms, int)
    if command.get("source") != fs.current_filename:
        _send_error(editor, session.token, fs.ord, GRAPH_STALE, AQE_GRAPH_ANALYSIS_FAILED)
        return
    current = Path(mw.col.media.dir()) / fs.current_filename
    output_format = _config().get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    params = region_params(str(current), str(runtime.output_dir()), stem, start_ms, end_ms, output_format, keep=keep)
    if command.get("beside") is True and keep:  # Copy Region (SPEC C14): this file and its state stay as they are
        to, names = command.get("to", fs.ord), list(editor.note.keys())
        if not _is_index(to) or to >= len(names):
            return
        summary = region_summary(start_ms, end_ms, keep=keep, beside=True)
        if to != fs.ord:
            summary = tr("Copied selection {0} into {1}.", f"{start_ms}-{end_ms} ms", names[to])
        _render(editor, session, fs, fs.begin_edit(fs.state), params, summary, tr("Copying region"), to=to)
        return
    summary = region_summary(start_ms, end_ms, keep=keep)
    label = tr("Deleting rest with ffmpeg") if keep else tr("Deleting region with ffmpeg")
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, label)


def _denoise(editor: Any, session: EditorSession, fs: FieldSession, algorithm: object, requested_limit: object) -> None:
    """Remove noise from the current file; the result is the new base (F-TB-14, F-OPS-06, F-OPS-12..15)."""
    config = _config()
    chosen = str(quick_value("denoise_algorithm", algorithm) or quick_settings(config)["denoise_algorithm"])
    post_filter = bool(config.get("deep_filter_post_filter", True))
    limit_db = int(quick_value(LIMIT, requested_limit) or quick_settings(config)["dpdfnet_attn_limit_db"])
    output_format = config.get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    params = denoise_params(
        str(_media_dir() / fs.current_filename),
        str(runtime.output_dir()),
        stem,
        chosen,
        output_format,
        post_filter=post_filter,
        limit_db=limit_db,
    )
    model_keeper().used()
    summary, label = denoise_summary(chosen, limit_db), denoise_label(chosen)
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, label)


def _shorten_pauses(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Cut the pauses with the field's level and numbers, on top of its speed and volume (F-TB-13, F-OPS-05,
    F-OPS-10). A value that is none falls back to the saved one."""
    config = _config()
    chosen = {
        "pause_aggressiveness": command.get("aggressiveness"),
        "pause_detection_algorithm": command.get("detector"),
    }
    detector = quick_value("pause_detection_algorithm", command.get("detector")) or "silencedetect"
    chosen |= {key: command.get(field) for field, key in PAUSE_KEYS[str(detector)].items()}
    known = {key: value for key, value in chosen.items() if quick_value(key, value) is not None}
    level = pause_settings({**pause_settings(config), **known})["pause_aggressiveness"]
    state = EditState(fs.state.speed, fs.state.volume_db, tuple(known.items()))
    _render_state(editor, session, fs, state, config, shorten_pauses_summary(level))


def _pitch_hum(editor: Any, session: EditorSession, fs: FieldSession, mode: object, settings: object) -> None:
    """Turn the current file into a hum with its pitch, found with the field's own graph settings; the result is the new
    base (F-TB-15, F-OPS-06, F-OPS-19, F-OPS-20)."""
    config = _config()
    chosen = str(quick_value("pitch_hum_mode", mode) or quick_settings(config)["pitch_hum_mode"])
    output_format = config.get("output_format", "source")
    params = pitch_hum_params(
        str(_media_dir() / fs.current_filename),
        str(runtime.output_dir()),
        make_output_stem(fs.current_filename, output_format),
        chosen,
        graph_settings(config, settings),
        output_format,
    )
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, pitch_hum_summary(chosen), tr("Rendering pitch hum"))


def _run_preset(editor: Any, session: EditorSession, fs: FieldSession, preset_id: object) -> None:
    """Run a saved preset's steps on the current file, one after another; the last file is the new base (F-TB-10,
    F-OPS-06, F-PRE-02). Then its graph is drawn, if it has one."""
    config = _config()
    try:
        preset = preset_by_id(config, preset_id)
    except ValueError as error:
        _send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
        return
    draw: DrawEvent | None = None
    if preset.graph is not None:
        draw = {"type": "draw", "note": session.token, "ord": fs.ord, "settings": preset.graph}
    root = runtime.artifact_root()
    steps = run_steps(
        preset, config, _media_dir() / fs.current_filename, runtime.output_dir(), lambda name: new_run(root, name)
    )
    try:
        params = next(steps, None)
    except ValueError as error:  # no room for Shorten Pauses' folder (Windows)
        _send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
        return
    if params is None:
        if draw is not None:
            _send(editor, draw)
        else:
            _send_status(editor, session.token, fs.ord, "info", PRESET_NO_CHANGES)
        return
    settings = [(step.operation, with_parameters(step.operation, config, step.parameters)) for step in preset.steps]
    if any(uses_model(*each) for each in settings):
        model_keeper().used()
    label = tr("Running {0}...", preset.name)
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, preset.name, label, steps=steps, draw=draw)
    runtime.clean_up_artifacts()


def _warm(model: object) -> None:
    """Load the model while its popover is open, so that the click does not wait for it (P4)."""
    if model not in NEURAL_MODEL_VALUES:
        return
    post_filter = bool(_config().get("deep_filter_post_filter", True))
    model_keeper().used()
    params = {"model": model, "post_filter": post_filter}
    runtime.client().request("warm", params, callback=lambda _reply: None)  # a failure shows when it is used


def model_keeper() -> ModelKeeper:
    global _keeper
    if _keeper is None:

        def needed() -> bool:
            return bool(HOLDERS) or any(s.fields for s in map(_session, list(SESSIONS)) if s is not None)

        def schedule(ms: int, fn: Callable[[], None]) -> None:
            assert mw is not None
            mw.progress.single_shot(ms, runtime.main_thread_work("model_keeper")(fn), False)

        _keeper = ModelKeeper(needed, lambda: runtime.client().release_models(), schedule)
    return _keeper


def _source_info(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Probe the field's current file for the Compress popover (F-TB-12); the page shows the answer."""
    path = _media_dir() / fs.current_filename
    editor_ref = weakref.ref(editor)

    def describe(reply: dict[str, Any]) -> dict[str, Any]:  # reader thread: stat stays off the main thread
        probe = reply.get("ok")
        if not isinstance(probe, dict):
            return {}
        try:
            size = path.stat().st_size
        except OSError:
            return {}
        return {"text": source_info_text(probe.get("bit_rate"), probe.get("sample_rate"), probe.get("channels"), size)}

    def done(described: dict[str, Any]) -> None:
        text = described.get("text")
        editor = editor_ref()
        if editor is None or _session(editor) is not session:
            return
        event = {"type": "source-info", "note": session.token, "ord": fs.ord, "file": fs.index}
        _send(editor, {**event, "text": text or SOURCE_INFO_FAILED, "error": text is None})  # type: ignore[typeddict-item]

    runtime.client().request("probe", {"path": str(path)}, callback=done, lane="background", on_reply=describe)


def analysis_source(fs: FieldSession) -> Path:
    """The file the graph analyzes: the field's current one."""
    return _media_dir() / fs.current_filename


def _analyze(editor: Any, session: EditorSession, fs: FieldSession, requested: object) -> None:
    """Analyze the field's current file with the field's graph settings, checked (F-GRA-01, F-GRA-11).

    The engine keeps the analysis cache (F-GRA-10). The graph event is encoded on the reader thread: a long
    clip's series are hundreds of KB of JSON, too much for the main thread (P7). An analysis reads only, so it
    does not hold the editor's one-operation lock: the page locks its toolbar while the user waits, and drops
    a graph for a file its field no longer shows. A newer analysis of the field cancels the older one.
    """
    config = _config()
    _drop_prefetch(editor, fs)  # one already computing still ends in the engine's cache, where this request finds it
    if any(button["command"] == "record-voice" for button in toolbar_buttons(config)):
        recording.warm_up()  # Record needs a graph first
    event = {"type": "graph", "note": session.token, "ord": fs.ord, "file": fs.index, "filename": fs.current_filename}

    def done(editor: Any | None, error: dict[str, Any] | None) -> None:
        if editor is None or error is None or error.get("code") == CANCELLED:
            return
        message = str(error.get("message") or GRAPH_FAILED)
        _send_error(editor, session.token, fs.ord, message, str(error.get("code") or AQE_GRAPH_ANALYSIS_FAILED))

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
        return {"script": _events_script([series])}

    def answered(reply: dict[str, Any]) -> None:
        if session.requests.get(key) == request_id:
            session.requests.pop(key)
        editor = editor_ref()
        if editor is None or _session(editor) is not session:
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


def _record(editor: Any, session: EditorSession, fs: FieldSession, requested: object) -> None:
    """Record the user's voice until the page's Stop (F-REC-01, F-REC-02); the editor stays busy until its pitch is
    drawn."""
    if recording.active() is not None:  # for another editor
        _send_status(editor, session.token, fs.ord, "info", STILL_PROCESSING)
        return
    editor_ref = weakref.ref(editor)
    path = _media_dir() / recording.take_name(fs.current_filename)

    def heard(level: float) -> None:
        _send(editor_ref(), {**running, "level": level})

    running: RecordingEvent = {"type": "recording", "note": session.token, "ord": fs.ord, "state": "recording"}
    try:
        started = recording.start(path, lambda: _session(editor_ref()) is session, heard)
    except recording.RecordingError as exc:
        _send_error(editor, session.token, fs.ord, str(exc), AQE_RECORDING_FAILED)
        return
    session.take = Take(fs.ord, graph_settings(_config(), requested), started)
    _send(editor, running)


def _stop_recording(editor: Any, session: EditorSession, ord_: int) -> None:
    take = session.take
    if take is None or take.ord != ord_:
        _send_error(editor, session.token, ord_, NO_RECORDING, AQE_RECORDING_FAILED)
        return
    editor_ref = weakref.ref(editor)

    def done(error: str | None) -> None:
        editor = editor_ref()
        if editor is None or _session(editor) is not session:
            take.recording.cancel()
        elif error is not None:
            _drop_take(editor, session, take, error)
        else:
            _send(editor, {"type": "recording", "note": session.token, "ord": ord_, "state": "analyzing"})
            _analyze_take(editor, session, take)

    take.recording.stop(done)


def _drop_take(editor: Any, session: EditorSession, take: Take, error: str) -> None:
    session.take = None
    take.recording.cancel()
    _send_error(editor, session.token, take.ord, error, AQE_RECORDING_FAILED)


def _analyze_take(editor: Any, session: EditorSession, take: Take) -> None:
    """Find the take's pitch as the field's graph found the clip's, to draw over it (F-REC-03, F-GRA-02)."""
    path = take.recording.path
    event = {"type": "take", "note": session.token, "ord": take.ord, "filename": path.name}

    def done(editor: Any | None, error: dict[str, Any] | None) -> None:
        if editor is None:
            take.recording.cancel()  # nobody will hear it
        elif error is not None:
            _drop_take(editor, session, take, str(error.get("message") or GRAPH_FAILED))
        else:
            session.take = None
            session.takes.setdefault(take.ord, {})[path.name] = path
            if not session.recorded:  # closing the window leaves the note as well, and no hook of Anki's tells
                editor.web.destroyed.connect(lambda _web, recorded=session.recorded: _left(recorded))
            session.recorded.add(path.name)

    _request_series(editor, session, f"take:{take.ord}", path, take.settings, (event, TAKE_FIELDS), done)


def _file_of(session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> Path:
    """What Folder and Share are about: the field's current file, or one of its recordings (F-TB-23, F-TB-24)."""
    if "take" in command:  # no file for an unknown one: never the clip in the place of a recording
        return session.takes.get(fs.ord, {}).get(str(command["take"]), Path())
    return _media_dir() / fs.current_filename


def _reveal(editor: Any, session: EditorSession, fs: FieldSession, path: Path) -> None:
    """Show ``path``, a file of the field's, in the file manager (F-TB-08)."""
    name = path.name
    try:
        file_reveal.reveal(path)
    except FileNotFoundError:
        _send_error(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
    except file_reveal.RevealError as exc:
        _send_error(editor, session.token, fs.ord, str(exc), AQE_FILE_REVEAL_FAILED)
    else:
        _send_status(editor, session.token, fs.ord, "info", tr("Showing {0} in folder", name))


def _share(editor: Any, session: EditorSession, fs: FieldSession, path: Path, target: object) -> None:
    """Upload ``path``, a file of the field's, then copy the link (F-TB-09).

    On a thread of its own, as in the original: a silent server would hold Anki's workers, which its other operations
    and its end wait for.
    """
    assert mw is not None
    taskman = mw.taskman
    if not isinstance(target, str) or target not in SHARE_TARGET_VALUES:
        _send_error(editor, session.token, fs.ord, SHARE_INVALID_TARGET, AQE_SHARE_FAILED)
        return
    if not path.is_file():
        _send_error(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
        return
    session.sharing = True
    editor_ref = weakref.ref(editor)

    def done(future: Any) -> None:
        session.sharing = False
        editor = editor_ref()
        current = editor is not None and _session(editor) is session
        try:
            url = future.result()
        except Exception as exc:  # the upload's failure is the user's status, whatever it was
            log.info("share failed: %s", exc)
            if current:
                _send_error(editor, session.token, fs.ord, tr("Share failed: {0}", exc), AQE_SHARE_FAILED)
            return
        from aqt.qt import QApplication

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(url)
        if current:
            text = share_status(target, path.name, url, copied=clipboard is not None)
            _send_status(editor, session.token, fs.ord, "info", text)

    def upload() -> None:
        future: Future[str] = Future()
        try:
            future.set_result(file_sharing.upload_file(path, target))
        except Exception as error:
            future.set_exception(error)
        taskman.run_on_main(lambda: done(future))

    def answered(agreed: bool) -> None:
        if agreed:
            threading.Thread(target=upload, name="snappy-share", daemon=True).start()
            return
        session.sharing = False
        editor = editor_ref()
        if editor is not None and _session(editor) is session:
            _send_status(editor, session.token, fs.ord, "info", tr("Not shared."))

    from .share_notice import ask_before_sharing

    ask_before_sharing(path.name, target, editor.web.window(), answered)


def _render(
    editor: Any,
    session: EditorSession,
    fs: FieldSession,
    generation: int,
    params: dict[str, Any],
    summary: str,
    label: str = PROCESSING_LABEL,
    *,
    steps: Generator[dict[str, Any], Path] | None = None,
    draw: DrawEvent | None = None,
    to: int | None = None,
) -> None:
    """Run the engine render for ``generation``, ``label`` saying so meanwhile; its file goes into the field with
    ``summary`` as status: in the place of the current file, or beside it, or in the field ``to``. A preset's further
    ``steps`` run first, each on the file before; ``draw`` follows the end."""
    assert mw is not None and mw.col is not None
    if not Path(params["source"]).is_file():
        fs.abandon(generation)
        _send_error(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
        return
    _drop_prefetch(editor, fs)
    editor_ref = weakref.ref(editor)
    token = session.token
    show_commands = bool(_config().get("show_ffmpeg_commands", False))

    key = fs.key

    def answered(reply: dict[str, Any]) -> dict[str, Any]:  # reader thread
        if steps is not None and "ok" in reply:
            output = Path(reply["ok"]["output"])
            if not fs.is_current(generation):
                steps.close()
                output.unlink(missing_ok=True)
                return {**reply, "media": None}
            try:
                return {"next": steps.send(output)}
            except StopIteration:
                pass  # that was the last one
            except ValueError as error:
                return {"error": {"code": AQE_AUDIO_PROCESSING_FAILED, "message": str(error)}}
        elif steps is not None:
            steps.close()
        return _add_to_media(reply, fs, generation, media)

    def done(reply: dict[str, Any]) -> None:
        if "next" in reply:
            if _is_current(editor_ref, token, fs, generation):
                request(reply["next"])
            return
        _on_render_done(editor_ref, token, fs, key, generation, reply, summary, denoises=denoises, draw=draw, to=to)

    def progress(update: dict[str, Any]) -> None:
        argv = update.get("ffmpeg_equivalent")
        editor = editor_ref()
        if argv is None or editor is None or not _is_current(editor_ref, token, fs, generation):
            return
        text, title = processing_status(argv, label, show_commands=show_commands)
        _send(
            editor, {"type": "status", "note": token, "ord": fs.ord, "kind": "processing", "text": text, "title": title}
        )

    media = mw.col.media
    denoises = any(step["op"] == "denoise" for step in params["steps"])

    def request(params: dict[str, Any]) -> None:
        session.requests[key] = runtime.client().request(
            "render", params, key=key, callback=done, on_reply=answered, on_progress=progress
        )

    request(params)


def _is_current(editor_ref: weakref.ref[Any], token: str, fs: FieldSession, generation: int) -> bool:
    """Whether the editor still shows the file this job was for, unchanged (F-UX-04, F-OPS-22)."""
    editor = editor_ref()
    session = _session(editor)
    if editor is None or session is None or session.token != token or editor.note is None:
        return False
    return any(fs is each for each in session.fields.get(fs.ord, ())) and fs.is_current(generation)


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
    editor_ref: weakref.ref[Any],
    token: str,
    fs: FieldSession,
    key: str,
    generation: int,
    reply: dict[str, Any],
    summary: str,
    *,
    denoises: bool = False,
    draw: DrawEvent | None = None,
    to: int | None = None,
) -> None:
    editor = editor_ref()
    session = _session(editor)
    if session is not None and session.token == token:
        session.requests.pop(key, None)
    if editor is None or not _is_current(editor_ref, token, fs, generation):
        _trash(reply.get("media"))  # moved on while the file was copied: take it back out
        return  # dropped silently (F-UX-04, F-OPS-22)
    if "ok" not in reply:
        fs.abandon(generation)
        error = reply.get("error", {})
        text = str(error.get("message", COMMAND_FAILED))
        if (error.get("detail") or {}).get("unchanged"):  # nothing went wrong: the file is small enough (F-OPS-18)
            _send_status(editor, token, fs.ord, "info", text)
            return
        if denoises:  # F-OPS-16
            text = f"{text} {SUPPORT_REPORT_HINT}"
        _send_error(editor, token, fs.ord, text, str(error.get("code", AQE_AUDIO_PROCESSING_FAILED)))
        return

    def apply() -> None:
        if _is_current(editor_ref, token, fs, generation):
            if to is None:
                _apply_output(editor, fs, generation, reply["media"], token, summary)
            elif to == fs.ord:
                _add_beside(editor, fs, generation, reply["media"], token, summary)
            else:
                fs.abandon(generation)
                _add_to(editor, fs, to, reply["media"], summary, made=True)
            if draw is not None and fs.current_filename == reply["media"]:
                _send(editor, draw)
        else:
            _trash(reply["media"])

    _once_saved(editor, apply)


def _apply_output(editor: Any, fs: FieldSession, generation: int, name: str, token: str, summary: str) -> None:
    old_html = editor.note.fields[fs.ord]
    reference = _reference(old_html, fs)
    if reference is None:
        fs.abandon(generation)
        _send_error(editor, token, fs.ord, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        _trash(name)
        return
    old_filename, old_base, old_state = fs.current_filename, fs.base_filename, fs.state
    fs.finish(generation, name, summary)
    new_html = replace_sound_reference(old_html, reference, name)
    _show_file(editor, fs, token, new_html, summary)
    runtime.persistent_undo().record(
        Edit(
            media_dir=_media_dir(),
            note_id=fs.note_id,
            ord=fs.ord,
            old_html=old_html,
            new_html=new_html,
            old_filename=old_filename,
            new_filename=name,
            old_base=old_base,
            new_base=fs.base_filename,
            old_state=old_state,
            new_state=fs.state,
            summary=summary,
        )
    )


def _add_beside(editor: Any, fs: FieldSession, generation: int, name: str, token: str, summary: str) -> None:
    """Copy Region (SPEC C14): the new file follows ``fs``'s, and those copied from it before; ``fs`` stays as it is."""
    old_html = editor.note.fields[fs.ord]
    fs.abandon(generation)
    if _reference(old_html, fs) is None:
        _send_error(editor, token, fs.ord, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        _trash(name)
        return
    last, *following = supported_sound_references(old_html)[fs.index :]
    for reference in following:
        if reference.filename not in fs.copies:
            break
        last = reference
    fs.copies.add(name)
    new_html = insert_sound_after(old_html, last, name)
    _write_field(editor, fs.ord, new_html)
    session = _session(editor)
    assert session is not None
    _follow(editor, session, fs.ord, shown=new_html)
    _say_copied(editor, session, fs.ord, fs.ord, name, summary, made=True)


def _say_copied(
    editor: Any, session: EditorSession, ord_: int, to: int, name: str, summary: str, *, made: bool
) -> None:
    """The status after a copy, which offers to remove it again (SPEC C18); ``made``: the file is only there for it."""
    session.copies[to, name] = made
    copied: Copied = {"ord": to, "name": name}
    _send(
        editor,
        {"type": "status", "note": session.token, "ord": ord_, "kind": "info", "text": summary, "copied": copied},
    )


def _copy_file(editor: Any, session: EditorSession, fs: FieldSession, to: object, take: object) -> None:
    """Add the current file to the field ``to`` as well (SPEC C18), or the recording ``take``, also to its own (C33)."""
    names = list(editor.note.keys())
    if not _is_index(to) or (to == fs.ord and take is None) or to >= len(names):  # type: ignore[operator]
        return
    assert isinstance(to, int)
    name = fs.current_filename
    if take is not None:
        path = session.takes.get(fs.ord, {}).get(str(take))
        if path is None or not path.is_file():
            text = REFERENCED_AUDIO_MISSING
            _send_error(editor, session.token, fs.ord, text, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
            return
        name = path.name
        session.recorded.discard(name)  # the note uses it: no question about it when the user leaves
    _add_to(editor, fs, to, name, tr("Copied {0} into {1}.", name, names[to]), made=False)


def _add_to(editor: Any, fs: FieldSession, to: int, name: str, summary: str, *, made: bool) -> None:
    """Put a sound at the end of another field, which gets a toolbar if it had none; its text stays as it is."""
    session = _session(editor)
    assert session is not None
    new_html = add_sound(editor.note.fields[to], name)
    _write_field(editor, to, new_html)
    if to in session.fields:
        _follow(editor, session, to, shown=new_html)
    elif not isinstance(editor, reviewer.ReviewerEditor):  # there, a field is where the card's template has it
        _new_toolbar(editor, session, to, new_html)
    _say_copied(editor, session, fs.ord, to, name, summary, made=made)


def _new_toolbar(editor: Any, session: EditorSession, ord_: int, html: str) -> None:
    """The field had no audio before, and has ``html`` now."""
    note_id, history_size = next((fs.note_id, fs.history_size) for files in session.fields.values() for fs in files)
    files = [ref.filename for ref in supported_sound_references(html)]
    session.fields[ord_] = [FieldSession(note_id, ord_, each, index) for index, each in enumerate(files)]
    _send(editor, _source_event(session.token, ord_, files, html))
    for fs in session.fields[ord_]:
        fs.history_size = history_size
        if note_id > 0:
            _load_persistent(editor, session.token, fs)
    _prefetch(editor, _config(), session.fields[ord_])


def show_new_audio(editor: Any) -> None:
    """Anki's new editor does not load its note again when the user adds audio, so its toolbars come this way."""
    session = _session(editor)
    if session is None or session.busy:
        return
    found = audio_fields(list(editor.note.fields))
    if not session.fields:
        if found:
            editor.web.eval(on_will_load_note("", editor.note, editor))
        return
    for field in found:
        if field["ord"] not in session.fields:
            _new_toolbar(editor, session, field["ord"], editor.note.fields[field["ord"]])


def _remove_copy(editor: Any, session: EditorSession, ord_: int, copied: object) -> None:
    """Take a copy back out of its field (SPEC C18); a file made for it goes to Anki's media trash."""
    to, name = (copied.get("ord"), copied.get("name")) if isinstance(copied, dict) else (None, None)
    if not isinstance(to, int) or not isinstance(name, str) or (to, name) not in session.copies:
        return
    made = session.copies.pop((to, name))
    new_html = without_last_sound(editor.note.fields[to], name)
    if new_html is None:
        _send_status(editor, session.token, ord_, "info", tr("The copy is no longer in the field."))
        return
    _write_field(editor, to, new_html)
    if to in session.fields:
        _follow(editor, session, to, shown=new_html)
    if not _in_note(editor, name):
        if made:
            _trash(name)
        elif any(name in takes for takes in session.takes.values()):
            session.recorded.add(name)
    _send_status(editor, session.token, ord_, "info", tr("Removed the copy again."))


def _write_field(editor: Any, ord_: int, new_html: str) -> None:
    assert mw is not None and mw.col is not None
    before = [ref.filename for ref in supported_sound_references(editor.note.fields[ord_])]
    editor.note.fields[ord_] = new_html
    if isinstance(editor, StandIn):
        editor.write()
    else:
        # setFields only changes the stores whose content differs: just this field. Anki then
        # saves the note through its own debounced "key" command, as when the user types.
        media = mw.col.media
        names = list(editor.note.keys())
        values = [media.escape_media_filenames(value) for value in editor.note.fields]
        # Before Anki 26.08 it takes [name, value] pairs; with two lists it would take "Back" for a pair and write "a".
        # The page cannot tell: another add-on may have wrapped the function.
        arguments = [names, values] if int_version() >= 260800 else [list(zip(names, values, strict=True))]
        session = _session(editor)
        assert session is not None
        changes = session.unseen.setdefault(ord_, [])
        changes.append((before, new_html))
        script = f"setFields({', '.join(map(json.dumps, arguments))})"
        editor.web.evalWithCallback(script, lambda _: changes.pop(0))


def _show_file(editor: Any, fs: FieldSession, token: str, new_html: str, text: str) -> None:
    """Put ``fs.current_filename`` in the field and the page, with ``text`` as status and the new history."""
    _write_field(editor, fs.ord, new_html)
    name = fs.current_filename
    fs.mtime_ns = _mtime_ns(name)  # one stat: a later change on disk resets the history (F-HIS-01)
    field: FieldEvent = {
        "type": "field",
        "note": token,
        "ord": fs.ord,
        "file": fs.index,
        "filename": name,
        "html": new_html,
        "text": text,
    }
    _send(editor, field, _history_event(token, fs))
    _prefetch(editor, _config(), [fs])
