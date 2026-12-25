"""The files in the note's fields: following what the user changes, writing what we change, history and copies."""

from __future__ import annotations

import itertools
import json
import weakref
from typing import TYPE_CHECKING, Any

from anki.utils import int_version
from aqt import mw

from . import reviewer, runtime, trigger_hooks
from .errors import (
    AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
    AQE_MEDIA_REFERENCED_AUDIO_MISSING,
    AQE_PERSISTENT_UNDO_UNAVAILABLE,
)
from .field_session import FieldSession, follow_files, normalize_history_size
from .l10n import tr
from .persistent_undo import Row, Target, restored_field_html, state_from_json
from .sound_refs import (
    add_sound,
    insert_sound_after,
    replace_sound_reference,
    supported_sound_references,
    without_last_sound,
)
from .stand_in import StandIn

if TYPE_CHECKING:
    from .contracts import (
        Copied,
        FieldEvent,
    )
from .editor_session import (
    NO_AUDIO,
    REFERENCED_AUDIO_MISSING,
    EditorSession,
    current_config,
    drop_prefetch,
    history_event,
    in_note,
    is_index,
    media_dir,
    mtime_ns,
    once_saved,
    prefetch,
    reference_of,
    send,
    send_error,
    send_status,
    session_of,
    source_event,
    trash,
)

NOTHING_TO = {"undo": tr("Nothing to undo."), "redo": tr("Nothing to redo.")}
HISTORY_ITEM_UNAVAILABLE = tr("That history item is no longer available.")
PERSISTENT_UNDO_UNAVAILABLE = tr(
    "Persistent undo is unavailable because this Anki build does not provide SQLite support."
)
EMPTY_UNDO_LABEL = tr("Previous edit")


def drop_late_saves(note: Any, session: EditorSession) -> None:
    """The page saves a field 600 ms after it changed. The save of an edit that comes when the next one is in the note,
    but not in the page yet, is no change of the user's: the next edit stays, and the page saves it soon."""
    for ord_, changes in session.unseen.items():
        names = [ref.filename for ref in supported_sound_references(note.fields[ord_])]
        if any(names == before for before, _html in changes):
            note.fields[ord_] = changes[-1][1]


def follow(editor: Any, session: EditorSession, ord_: int, *, shown: str | None = None) -> str | None:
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
                drop_prefetch(editor, fs)
            send(editor, source_event(token, ord_, [], shown))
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
            drop_prefetch(editor, fs)
    prefetch(editor, current_config(), files)
    send(editor, source_event(token, ord_, names, shown), *(history_event(token, fs) for fs in files))
    if note_id > 0:
        for fs in files:
            if all(fs is not kept for kept in old):
                load_persistent(editor, token, fs)
    return html


def check_disk(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Before a command: the same file changed on disk resets its history (F-HIS-01)."""
    if fs.base_filename != fs.current_filename and mtime_ns(fs.base_filename) is None:
        fs.rebase()  # the file its edits started from was deleted since, by Check Media for example
    if fs.sync(fs.current_filename, mtime_ns(fs.current_filename)):
        send(editor, history_event(session.token, fs))
        if fs.note_id > 0:
            load_persistent(editor, session.token, fs)


def go_in_history(
    editor: Any, session: EditorSession, fs: FieldSession, old_html: str, direction: object, steps: object
) -> None:
    """Undo or redo ``steps`` entries of this file's history (F-HIS-01, F-TB-19); the jump is validated here."""
    fs.history_size = normalize_history_size(current_config().get("editor_history_size"))
    token = session.token
    if (
        direction not in NOTHING_TO
        or not isinstance(steps, int)
        or isinstance(steps, bool)
        or not 1 <= steps <= fs.history_size
    ):
        send_status(editor, token, fs.ord, "info", HISTORY_ITEM_UNAVAILABLE)
        return
    reference = reference_of(old_html, fs)
    assert reference is not None  # checked by follow
    if direction == "undo" and not fs.undo:
        _restore_persistent(editor, session, fs, old_html, steps)
        return
    names = fs.names(str(direction), steps)
    if not names:
        reason = NOTHING_TO[str(direction)] if steps == 1 else HISTORY_ITEM_UNAVAILABLE
        send_status(editor, token, fs.ord, "info", reason)
        return
    if mtime_ns(names[-1]) is None:  # deleted since, by Check Media for example
        send_error(editor, token, fs.ord, PERSISTENT_UNDO_UNAVAILABLE, AQE_PERSISTENT_UNDO_UNAVAILABLE)
        return
    drop_prefetch(editor, fs)
    text = fs.jump(str(direction), steps)
    assert text is not None
    undone = direction == "undo"
    edits = [(new, old) if undone else (old, new) for old, new in itertools.pairwise(names)]
    target = Target(media_dir(), fs.note_id, fs.ord, old_html, fs.index)
    runtime.persistent_undo().mark_edits(target, edits, undone=undone)
    show_file(editor, fs, token, replace_sound_reference(old_html, reference, fs.current_filename), text)
    if not fs.undo:
        load_persistent(editor, token, fs)  # back at the start of this session: older history may continue


def _field_for(editor_ref: weakref.ref[Any], token: str, fs: FieldSession, generation: int, html: str | None) -> Any:
    """The editor if it still shows this file as when the work started (F-UX-04), else None.

    With ``html``, the field must still be exactly that; without, it must still show ``fs.current_filename``.
    """
    editor = editor_ref()
    session = session_of(editor)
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
    return editor if reference_of(field_html, fs) is not None else None


def load_persistent(editor: Any, token: str, fs: FieldSession) -> None:
    """Read the persistent undo chain for this field on the worker thread, then show it (F-HIS-02)."""
    html = editor.note.fields[fs.ord]
    editor_ref = weakref.ref(editor)
    generation = fs.generation

    def done(rows: list[Row] | None) -> None:
        editor = _field_for(editor_ref, token, fs, generation, None)
        if editor is None or fs.undo or fs.busy:
            return
        fs.persistent = [row.status_summary.strip() or EMPTY_UNDO_LABEL for row in rows or []]
        send(editor, history_event(token, fs))

    runtime.persistent_undo().chain(Target(media_dir(), fs.note_id, fs.ord, html, fs.index), fs.history_size, done)


def _restore_persistent(editor: Any, session: EditorSession, fs: FieldSession, html: str, steps: int) -> None:
    """Undo ``steps`` rows of the persistent history; the worker checks the media fingerprints first."""
    editor_ref = weakref.ref(editor)
    generation = fs.generation
    token = session.token
    session.restoring = True

    def done(rows: list[Row] | None) -> None:
        once_saved(editor_ref(), lambda: restore(rows))

    def restore(rows: list[Row] | None) -> None:
        session.restoring = False
        editor = _field_for(editor_ref, token, fs, generation, html)
        if editor is None:
            editor = _field_for(editor_ref, token, fs, generation, None)
            if editor is not None:  # the user typed around the audio meanwhile: the same on the field as it is now
                _restore_persistent(editor, session, fs, editor.note.fields[fs.ord], steps)
                return
            editor = editor_ref()
            if (now := session_of(editor)) is not None and now.token == token:
                send_status(editor, token, fs.ord, "info", HISTORY_ITEM_UNAVAILABLE)
            return
        if rows is None:
            send_error(editor, token, fs.ord, PERSISTENT_UNDO_UNAVAILABLE, AQE_PERSISTENT_UNDO_UNAVAILABLE)
            return
        restored: str | None = html
        for row in rows[:steps]:
            restored = restored_field_html(restored, row) if restored is not None else None
        if len(rows) < steps or restored is None:
            send_status(editor, token, fs.ord, "info", NOTHING_TO["undo"] if steps == 1 else HISTORY_ITEM_UNAVAILABLE)
            return
        row = rows[steps - 1]
        base_filename, state = state_from_json(row.old_state_json, row.old_filename)
        drop_prefetch(editor, fs)
        text = fs.restore(row.old_filename, base_filename, state, row.status_summary)
        runtime.persistent_undo().mark_undone([undone.id for undone in rows[:steps]])
        show_file(editor, fs, token, restored, text)
        load_persistent(editor, token, fs)

    runtime.persistent_undo().chain(Target(media_dir(), fs.note_id, fs.ord, html, fs.index), fs.history_size, done)


def add_beside(editor: Any, fs: FieldSession, generation: int, name: str, token: str, summary: str) -> None:
    """Copy Region (SPEC C14): the new file follows ``fs``'s, and those copied from it before; ``fs`` stays as it is."""
    old_html = editor.note.fields[fs.ord]
    fs.abandon(generation)
    if reference_of(old_html, fs) is None:
        send_error(editor, token, fs.ord, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        trash(name)
        return
    last, *following = supported_sound_references(old_html)[fs.index :]
    for reference in following:
        if reference.filename not in fs.copies:
            break
        last = reference
    fs.copies.add(name)
    new_html = insert_sound_after(old_html, last, name)
    write_field(editor, fs.ord, new_html)
    session = session_of(editor)
    assert session is not None
    follow(editor, session, fs.ord, shown=new_html)
    _say_copied(editor, session, fs.ord, fs.ord, name, summary, made=True)


def _say_copied(
    editor: Any, session: EditorSession, ord_: int, to: int, name: str, summary: str, *, made: bool
) -> None:
    """The status after a copy, which offers to remove it again (SPEC C18); ``made``: the file is only there for it."""
    session.copies[to, name] = made
    copied: Copied = {"ord": to, "name": name}
    send(
        editor,
        {"type": "status", "note": session.token, "ord": ord_, "kind": "info", "text": summary, "copied": copied},
    )


def copy_file(editor: Any, session: EditorSession, fs: FieldSession, to: object, take: object) -> None:
    """Add the current file to the field ``to`` as well (SPEC C18), or the recording ``take``, also to its own (C33)."""
    names = list(editor.note.keys())
    if not is_index(to) or (to == fs.ord and take is None) or to >= len(names):  # type: ignore[operator]
        return
    assert isinstance(to, int)
    name = fs.current_filename
    if take is not None:
        path = session.takes.get(fs.ord, {}).get(str(take))
        if path is None or not path.is_file():
            text = REFERENCED_AUDIO_MISSING
            send_error(editor, session.token, fs.ord, text, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
            return
        name = path.name
        session.recorded.discard(name)  # the note uses it: no question about it when the user leaves
    add_to(editor, fs, to, name, tr("Copied {0} into {1}.", name, names[to]), made=False)


def add_to(editor: Any, fs: FieldSession, to: int, name: str, summary: str, *, made: bool) -> None:
    """Put a sound at the end of another field, which gets a toolbar if it had none; its text stays as it is."""
    session = session_of(editor)
    assert session is not None
    new_html = add_sound(editor.note.fields[to], name)
    write_field(editor, to, new_html)
    if to in session.fields:
        follow(editor, session, to, shown=new_html)
    elif not isinstance(editor, reviewer.ReviewerEditor):  # there, a field is where the card's template has it
        new_toolbar(editor, session, to, new_html)
    _say_copied(editor, session, fs.ord, to, name, summary, made=made)


def new_toolbar(editor: Any, session: EditorSession, ord_: int, html: str) -> None:
    """The field had no audio before, and has ``html`` now."""
    note_id, history_size = next((fs.note_id, fs.history_size) for files in session.fields.values() for fs in files)
    files = [ref.filename for ref in supported_sound_references(html)]
    session.fields[ord_] = [FieldSession(note_id, ord_, each, index) for index, each in enumerate(files)]
    send(editor, source_event(session.token, ord_, files, html))
    for fs in session.fields[ord_]:
        fs.history_size = history_size
        if note_id > 0:
            load_persistent(editor, session.token, fs)
    prefetch(editor, current_config(), session.fields[ord_])


def remove_copy(editor: Any, session: EditorSession, ord_: int, copied: object) -> None:
    """Take a copy back out of its field (SPEC C18); a file made for it goes to Anki's media trash."""
    to, name = (copied.get("ord"), copied.get("name")) if isinstance(copied, dict) else (None, None)
    if not isinstance(to, int) or not isinstance(name, str) or (to, name) not in session.copies:
        return
    made = session.copies.pop((to, name))
    new_html = without_last_sound(editor.note.fields[to], name)
    if new_html is None:
        send_status(editor, session.token, ord_, "info", tr("The copy is no longer in the field."))
        return
    write_field(editor, to, new_html)
    if to in session.fields:
        follow(editor, session, to, shown=new_html)
    if not in_note(editor, name):
        if made:
            trash(name)
        elif any(name in takes for takes in session.takes.values()):
            session.recorded.add(name)
    send_status(editor, session.token, ord_, "info", tr("Removed the copy again."))


def write_field(editor: Any, ord_: int, new_html: str) -> None:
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
        session = session_of(editor)
        assert session is not None
        changes = session.unseen.setdefault(ord_, [])
        changes.append((before, new_html))
        script = f"setFields({', '.join(map(json.dumps, arguments))})"
        editor.web.evalWithCallback(script, lambda _: changes.pop(0))


def show_file(editor: Any, fs: FieldSession, token: str, new_html: str, text: str) -> None:
    """Put ``fs.current_filename`` in the field and the page, with ``text`` as status and the new history."""
    trigger_hooks.on_toolbar_edit(editor.note, fs.current_filename)
    write_field(editor, fs.ord, new_html)
    name = fs.current_filename
    fs.mtime_ns = mtime_ns(name)  # one stat: a later change on disk resets the history (F-HIS-01)
    field: FieldEvent = {
        "type": "field",
        "note": token,
        "ord": fs.ord,
        "file": fs.index,
        "filename": name,
        "html": new_html,
        "text": text,
    }
    send(editor, field, history_event(token, fs))
    prefetch(editor, current_config(), [fs])
