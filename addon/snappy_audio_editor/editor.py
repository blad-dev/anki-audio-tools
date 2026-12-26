"""Editor glue: note-load hook, bridge commands and applying engine results (SPEC §5.2, §5.5)."""

from __future__ import annotations

import itertools
import json
import time
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import new_editor, recording, reviewer, runtime, shortcuts
from .editor_mount import (
    AGAIN_JS,
    HEAR_JS,
    PLAY_KEYS,
    audio_fields,
    bootstrap_js,
    marker_settings,
    play_settings,
    play_value,
    settings_js,
)
from .errors import (
    AQE_AUDIO_PROCESSING_FAILED,
    AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
    AQE_SETTINGS_INVALID_PAYLOAD,
)
from .field_session import FieldSession, normalize_history_size
from .l10n import tr
from .operations import (
    EDIT_OPS,
)
from .presets import preset_options
from .text_size import size_percent
from .toolbar import quick_settings, quick_value, toolbar_buttons

if TYPE_CHECKING:
    from .contracts import (
        MountField,
    )
from .editor_fields import (
    check_disk,
    copy_file,
    drop_late_saves,
    follow,
    go_in_history,
    load_persistent,
    new_toolbar,
    remove_copy,
)
from .editor_session import (
    NO_AUDIO,
    PREFETCHES,
    SESSIONS,
    STILL_PROCESSING,
    STOPPED,
    EditorSession,
    current_config,
    events_script,
    in_note,
    is_index,
    later,
    left,
    log,
    once_saved,
    prefetch,
    send,
    send_aside,
    send_error,
    send_status,
    session_of,
    trash,
    warm,
)

_tokens = itertools.count(1)
SPLIT_DEFAULTS_SAVED = tr("Saved quick settings as defaults.")
OPENED, CLOSED = tr("Opened settings."), tr("Closed settings.")
SPLIT_DEFAULTS_INVALID = tr("Could not save those quick settings.")
GRAPH_STALE = tr("The selected graph no longer matches the current audio.")
RECOVERY_STALE = tr("The audio changed before conversion. Try playing it again, then convert the current file.")
CUT_SHORT = tr("The note was loaded again, and that ended the recording.")
FILE_GONE = tr("This audio file is no longer in the field.")
RETRY_MS = 300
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
# The play, toolbar and quick settings each editor page holds, as sent (SPEC §5.3).
PAGE_CONFIG: weakref.WeakKeyDictionary[Any, str] = weakref.WeakKeyDictionary()
_WATCHED: weakref.WeakSet[Any] = weakref.WeakSet()
_PLAYS: weakref.WeakSet[Any] = weakref.WeakSet()  # the browsers whose editor may play without a click
_CARDS: weakref.WeakKeyDictionary[Any, int | None] = weakref.WeakKeyDictionary()  # what each browser shows
_COMING: weakref.WeakSet[Any] = weakref.WeakSet()  # editors whose page starts to load only now
# The editors whose page knows that the engine cannot work yet.
_TOLD: weakref.WeakSet[Any] = weakref.WeakSet()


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
    if editor in PREFETCHES:
        PREFETCHES[editor].clear()


def stop_all() -> None:
    """The recorder and the engine stop: whatever waits for them ends here, as nothing will come. Anki may stay open."""
    for editor, session in list(SESSIONS.items()):
        if session_of(editor) is not session:
            continue
        waiting = {fs.ord for files in session.fields.values() for fs in files if fs.busy}
        waiting |= {ord_ for ord_ in session.fields if f"graph:{ord_}" in session.requests}
        if session.take is not None:
            waiting.add(session.take.ord)
        _let_go(editor)
        session.take = None
        session.requests.clear()
        for ord_ in waiting:
            send_status(editor, session.token, ord_, "info", STOPPED)


def _same_note(one: Any, other: Any) -> bool:
    return one is other or bool(getattr(one, "id", 0) and one.id == getattr(other, "id", 0))


def close(editor: Any) -> None:
    """``editor`` shows no note any more; its page takes the toolbars away."""
    if editor in SESSIONS:
        _let_go(editor)
        left(SESSIONS.pop(editor).recorded, getattr(editor, "parentWindow", None))
        shortcuts.remove(editor)
        editor.web.eval(bootstrap_js({"note": "", "fields": []}, ""))


def on_will_load_note(js: str, note: Any, editor: Any) -> str:
    found = audio_fields(list(note.fields))
    if _goes_on(editor, note, found):
        return f"{js}\n{AGAIN_JS}"
    previous = SESSIONS.get(editor)
    opened = previous is None or not _same_note(previous.note, note)
    hear = opened and bool(found) and _plays_by_itself(editor, getattr(note, "id", 0))
    _token, mount = open_note(editor, note, found, hear=hear)
    return f"{js}\n{mount}"


def _plays_by_itself(editor: Any, note_id: int) -> bool:
    """Whether a card's sounds are heard as it opens (SPEC C57): in Anki's browser. Those of the card under review would
    tell the answer, there as in the window that edits it, a preview plays them itself, and a recording would have them
    on it."""
    from aqt.browser.browser import Browser

    browser = editor.parentWindow
    if not isinstance(browser, Browser) or browser._previewer is not None or recording.active() is not None:
        return False
    reviewed = mw.reviewer.card if mw is not None and mw.state == "review" else None
    if reviewed is not None and reviewed.nid == note_id:
        return False
    if current_config().get("play_on_open", True) is not True:
        return False
    if browser not in _PLAYS:
        _PLAYS.add(browser)
        editor.web.setPlaybackRequiresGesture(False)  # else Chromium plays nothing before the first click on the page
    return True


def on_browser_row(browser: Any) -> None:
    """Another card of the note that is shown: Anki's page only gets the same note again, so the card's own opening is
    told from here."""
    card = browser.card if browser.singleCard else None
    before = _CARDS.get(browser)
    _CARDS[browser] = card and card.id
    if card is None or browser.editor is None or card.id == before:
        return
    editor = new_editor.of(browser.editor) or browser.editor
    session = session_of(editor)
    if (
        session is not None
        and session.fields
        and getattr(session.note, "id", 0) == card.nid
        and not any(session.takes.values())  # the next file to be heard would take the user's attempts away
        and _plays_by_itself(editor, card.nid)
    ):
        editor.web.eval(HEAR_JS)


def _goes_on(editor: Any, note: Any, found: list[MountField]) -> bool:
    """Whether Anki only loads the shown note once more, with the same sounds: something else has changed it (a tag, a
    trigger, another window). What runs goes on then, a recording above all, and the graphs and attempts stay."""
    session = SESSIONS.get(editor)
    if session is None or session.missed or session.lost or not found or any(session.unseen.values()):
        return False
    if not _same_note(session.note, note):
        return False
    shown = {ord_: [fs.current_filename for fs in files] for ord_, files in session.fields.items()}
    if shown != {field["ord"]: field["files"] for field in found} or not _page_has(editor, note):
        return False
    session.note = note
    return True


def _page_config(note: Any, config: dict[str, Any]) -> dict[str, Any]:
    """What an editor's page needs of the settings for ``note``."""
    presets = preset_options(config)
    toolbar = [item for item in toolbar_buttons(config) if item["command"] != "preset" or presets]  # F-TB-04
    page_config: dict[str, Any] = {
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
    if bool(config.get("show_graph_by_default", True)):
        page_config["graph"] = True
    if runtime.TEST_MODE:
        page_config["test"] = True
    return page_config


def _page_has(editor: Any, note: Any) -> bool:
    """Whether ``editor``'s page is still there with all it needs for ``note``."""
    return PAGE_CONFIG.get(editor) == json.dumps(_page_config(note, current_config()), sort_keys=True)


def _new_page_config(editor: Any, note: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    """What ``editor``'s page needs of the settings for ``note``; None when it has it."""
    page_config = _page_config(note, config)
    key = json.dumps(page_config, sort_keys=True)
    known = PAGE_CONFIG.get(editor) == key
    if not known:
        _watch_page(editor)
        if not getattr(editor.web, "_domDone", True):
            _COMING.add(editor)
        PAGE_CONFIG[editor] = key
        shortcuts.remove(editor)
    if not shortcuts.installed(editor):
        shortcuts.install(editor, config)
    return None if known else page_config


def open_note(editor: Any, note: Any, found: list[MountField], *, hear: bool = False) -> tuple[str, str]:
    """Start a session on ``note``'s audio fields ``found``: its token, and the script that shows it on the page and,
    with ``hear``, plays its sounds."""
    _let_go(editor)
    previous = SESSIONS.get(editor)
    cut_short = previous is not None and previous.take is not None and _same_note(previous.note, note)
    note_id = int(getattr(note, "id", 0) or 0)
    token = str(next(_tokens))
    fields = {
        item["ord"]: [FieldSession(note_id, item["ord"], name, index) for index, name in enumerate(item["files"])]
        for item in found
    }
    session = SESSIONS[editor] = EditorSession(token, fields, note)
    if previous is not None and previous.recorded:
        if _same_note(previous.note, note):
            session.recorded = previous.recorded
        else:
            left(previous.recorded, getattr(editor, "parentWindow", None))
    config = current_config() if found else {}
    if note_id > 0:
        history_size = normalize_history_size(config.get("editor_history_size"))
        for files in session.fields.values():
            for fs in files:
                fs.history_size = history_size
                load_persistent(editor, token, fs)
    page_config: dict[str, Any] | None = None
    if found:
        page_config = _new_page_config(editor, note, config)
        prefetch(editor, config, [fs for files in fields.values() for fs in files])
    data: dict[str, Any] = {"note": token, "fields": found}
    if hear:
        data["hear"] = True
    mount = bootstrap_js(data, runtime.web_url("editor-core.js"), page_config)
    if (note := runtime.engine_note()) and found:
        mount += "\n" + events_script([{"type": "engine", "text": note}])
        _TOLD.add(editor)
    if cut_short and found:
        ord_ = found[0]["ord"]
        mount += "\n" + events_script(
            [{"type": "status", "note": token, "ord": ord_, "kind": "info", "text": CUT_SHORT}]
        )
    if page_config is not None and runtime.TEST_MODE:
        mount = (Path(__file__).parent / "web" / "editor-test.js").read_text(encoding="utf-8") + "\n" + mount
    return token, mount


def _open_settings(editor: Any, session: EditorSession, ord_: int) -> None:
    """Open Settings (F-TB-20)."""
    from .settings_dialog import open_settings

    editor_ref = weakref.ref(editor)

    def closed(saved: bool) -> None:
        editor = editor_ref()
        session = session_of(editor)
        if editor is None or session is None or not session.fields:
            return  # another note by now, without audio
        if saved and session.busy:  # the new settings come once that is done, and so does the word of them
            later(RETRY_MS, lambda: closed(saved))
        else:
            send_aside(editor, session.token, ord_ if ord_ in session.fields else min(session.fields), CLOSED)

    open_settings(closed)
    send_aside(editor, session.token, ord_, OPENED)


def on_settings_saved() -> None:
    """Every open editor goes on with the settings just saved, wherever that was (F-TB-20)."""
    for editor in list(SESSIONS):
        _follow_settings(weakref.ref(editor), 0)


def _follow_settings(editor_ref: weakref.ref[Any], wait_ms: int) -> None:
    def follow_them() -> None:
        editor = editor_ref()
        session = session_of(editor)
        if editor is None or session is None or not session.fields:
            return  # its next note comes with them
        if session.busy:  # nothing is taken from under it
            _follow_settings(editor_ref, RETRY_MS)
            return
        config = current_config()
        files = [fs for each in session.fields.values() for fs in each]
        for fs in files:
            fs.history_size = normalize_history_size(config.get("editor_history_size"))
        page_config = _new_page_config(editor, session.note, config)
        if page_config is not None:
            editor.web.eval(settings_js(page_config))
            prefetch(editor, config, files)

    later(wait_ms, follow_them)


def _watch_page(editor: Any) -> None:
    """A reloaded editor page has lost its config, so the next note sends it again. Not so the page of a new window:
    what it is to know waits in Anki until it is there."""
    if editor in _WATCHED:
        return
    _WATCHED.add(editor)
    ref = weakref.ref(editor)

    def forget() -> None:
        alive = ref()
        if alive is not None and alive not in _COMING:
            PAGE_CONFIG.pop(alive, None)

    def there(_ok: bool) -> None:
        alive = ref()
        if alive is not None:
            _COMING.discard(alive)

    editor.web.loadStarted.connect(forget)
    editor.web.loadFinished.connect(there)


def on_engine_note(note: str) -> None:
    """The engine's download goes on, or it can work now (``note`` is empty)."""
    for editor in list(_TOLD) if not note else list(SESSIONS):
        if editor.web is not None:
            send(editor, {"type": "engine", "text": note})
        if note:
            _TOLD.add(editor)
    if not note:
        _TOLD.clear()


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
    session = session_of(context)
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
    once_saved(context, lambda: _on_command(context, command))
    return (True, None)


def _on_command(context: Any, command: dict[str, Any]) -> None:
    session = session_of(context)
    if session is None or command.get("note") != session.token:
        return  # another note by now
    ord_ = command.get("ord")
    if not is_index(ord_) or ord_ not in session.fields or command.get("cmd") not in COMMANDS:
        return
    assert isinstance(ord_, int)
    try:
        _run_command(context, session, ord_, command)
    except Exception as error:  # an error of ours must not leave the toolbar locked
        log.exception("command %s failed", command["cmd"])
        text = tr("Audio processing failed. The note was not changed. ({0})", error)
        send_error(context, session.token, ord_, text, AQE_AUDIO_PROCESSING_FAILED)


def _run_command(editor: Any, session: EditorSession, ord_: int, command: dict[str, Any]) -> None:
    from . import editor_edits, editor_files, editor_graph  # not before a click: the first toolbar comes sooner

    index = command.get("file")
    if command["cmd"] == "defaults":
        _save_defaults(editor, session, ord_, command.get("values"))
        return
    if command["cmd"] == "settings":
        _open_settings(editor, session, ord_)
        return
    if command["cmd"] == "warm":
        warm(command.get("model"))
        return
    if command["cmd"] == "record-stop":
        end = editor_graph.drop_recording if command.get("drop") else editor_graph.stop_recording
        end(editor, session, ord_)
        return
    if command["cmd"] == "stop":
        _stop(editor, session, ord_)
        return
    if command["cmd"] == "remove-take":
        path = session.takes.get(ord_, {}).pop(str(command.get("take")), None)
        if path is not None:
            session.recorded.discard(path.name)
            if not in_note(editor, path.name):  # else it was copied into a field (SPEC C33)
                trash(path.name)
        return
    if command["cmd"] == "remove-copy" and not session.busy:
        copied = command.get("copied")
        once_saved(editor, lambda: session_of(editor) is session and remove_copy(editor, session, ord_, copied))
        return
    if not is_index(index):
        return
    assert isinstance(index, int)
    if command["cmd"] == "source-info":
        fs = _picked(session.fields[ord_], index, command.get("name"))
        if fs is not None:
            editor_files.source_info(editor, session, fs)
        return
    if session.busy:
        send_status(editor, session.token, ord_, "processing", STILL_PROCESSING)
        return
    count = len(session.fields[ord_])
    html = follow(editor, session, ord_)
    if html is None:
        send_error(editor, session.token, ord_, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        return
    # What is said is compared with the sound on the page, and with no other.
    changed = len(session.fields[ord_]) != count or command["cmd"] == "record"
    fs = _picked(session.fields[ord_], index, command.get("name"), changed=changed)
    if fs is None:
        send_error(editor, session.token, ord_, FILE_GONE, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        return
    check_disk(editor, session, fs)
    if command["cmd"] == "edit" and command.get("op") in EDIT_OPS:
        editor_edits.start_edit(editor, session, fs, command["op"], command.get("value"))
    elif command["cmd"] == "convert":
        editor_edits.convert(editor, session, fs, command.get("format"), command.get("source"))
    elif command["cmd"] == "reveal":
        editor_files.reveal(editor, session, fs, editor_files.file_of(session, fs, command))
    elif command["cmd"] == "share":
        editor_files.share(editor, session, fs, editor_files.file_of(session, fs, command), command.get("target"))
    elif command["cmd"] == "compress":
        editor_edits.compress(editor, session, fs, command)
    elif command["cmd"] == "loudness":
        editor_edits.same_loudness(editor, session, fs)
    elif command["cmd"] == "copy-file":
        to, take = command.get("to"), command.get("take")
        once_saved(editor, lambda: session_of(editor) is session and copy_file(editor, session, fs, to, take))
    elif command["cmd"] == "region":
        editor_edits.delete_region(editor, session, fs, command)
    elif command["cmd"] == "denoise":
        editor_edits.denoise(editor, session, fs, command.get("algorithm"), command.get("limit_db"))
    elif command["cmd"] == "remove-pauses":
        editor_edits.shorten_pauses(editor, session, fs, command)
    elif command["cmd"] == "pitch-hum":
        editor_edits.pitch_hum(editor, session, fs, command.get("mode"), command.get("settings"))
    elif command["cmd"] == "preset":
        editor_edits.run_preset(editor, session, fs, command.get("id"))
    elif command["cmd"] == "history":
        go_in_history(editor, session, fs, html, command.get("direction"), command.get("steps"))
    elif command["cmd"] == "analyze":
        editor_graph.analyze(editor, session, fs, command.get("settings"))
    elif command["cmd"] == "record":
        editor_graph.record(editor, session, fs, command.get("settings"))


def _stop(editor: Any, session: EditorSession, ord_: int) -> None:
    """End what the user waits for in the field (SPEC C32): its edit, whose result would be stale from now on, or its
    graph. Nothing, when it ended on its own meanwhile."""
    running = [fs for fs in session.fields[ord_] if fs.busy]
    graph = f"graph:{ord_}"
    if not running and (session.busy or graph not in session.requests):
        return
    for fs in running:
        fs.cancel()  # first: a result that comes just now is stale already
    for key in [fs.key for fs in running] or [graph]:
        if key in session.requests:
            runtime.client().cancel(session.requests.pop(key))
    send_status(editor, session.token, ord_, "info", STOPPED)


def _picked(files: list[FieldSession], index: int, name: object, *, changed: bool = False) -> FieldSession | None:
    """The file a command means: the one the page showed at ``index``, wherever it is by now. With another file in its
    place, that one, unless the field has more or fewer files than before (``changed``): then nobody knows."""
    same = [fs for fs in files if fs.current_filename == name]
    if same:
        return min(same, key=lambda fs: abs(fs.index - index))
    return files[index] if index < len(files) and (not changed or name is None) else None


def on_field_changed_by_user(note: Any) -> None:
    """Anki stored a field the user changed (typing timer, or leaving the field): follow its audio file.

    While an operation runs nothing changes here; afterwards ``_catch_up`` does it.
    """
    for editor, session in list(SESSIONS.items()):
        if editor.note is not note or session_of(editor) is not session:
            continue
        drop_late_saves(note, session)
        if session.busy:
            _catch_up(editor, session)
            continue
        for ord_ in list(session.fields):
            follow(editor, session, ord_)


def _catch_up(editor: Any, session: EditorSession) -> None:
    """Follow what the user changed during an operation, once that is over."""
    if session.behind:
        return
    session.behind = True
    editor_ref = weakref.ref(editor)

    def look() -> None:
        session.behind = False
        editor = editor_ref()
        if editor is None or session_of(editor) is not session:
            return
        if session.busy:
            _catch_up(editor, session)
            return
        for ord_ in list(session.fields):
            follow(editor, session, ord_)
        if isinstance(editor, new_editor.NewEditorNote):
            show_new_audio(editor)

    later(RETRY_MS, look)


def _save_defaults(editor: Any, session: EditorSession, ord_: int, values: object) -> None:
    """Promote a field's quick settings to the defaults, all or none (F-SPL-04); the page's untouched fields
    follow (F-SPL-06)."""
    assert mw is not None
    checked: dict[str, object] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        checked[key] = play_value(key, value) if key in PLAY_KEYS else quick_value(key, value)
    if not checked or None in checked.values():
        send_aside(editor, session.token, ord_, SPLIT_DEFAULTS_INVALID, AQE_SETTINGS_INVALID_PAYLOAD)
        return
    config = {**current_config(), **checked}
    runtime.save_config(config)
    send(
        editor,
        {
            "type": "defaults",
            "note": session.token,
            "ord": ord_,
            "quick": quick_settings(config),
            "play": play_settings(config),
        },
    )
    send_aside(editor, session.token, ord_, SPLIT_DEFAULTS_SAVED)


def show_new_audio(editor: Any) -> None:
    """Anki's new editor does not load its note again when the user adds audio, so its toolbars come this way."""
    session = session_of(editor)
    if session is None or session.busy:
        return
    found = audio_fields(list(editor.note.fields))
    if not session.fields:
        if found:
            editor.web.eval(on_will_load_note("", editor.note, editor))
        return
    for field in found:
        if field["ord"] not in session.fields:
            new_toolbar(editor, session, field["ord"], editor.note.fields[field["ord"]])
