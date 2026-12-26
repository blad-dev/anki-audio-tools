"""The toolbar in Anki's new editor (SPEC C39): ``aqt.editor.NewEditor``, a Svelte page that has the note itself.

Python knows only the note's id there, and in the Add window not even that. Our script in the page
(ui/src/editor/svelte.ts) says which note it shows and what is in its fields, and puts our edits in; Anki's page stores
them. editor.py runs this editor as it runs Anki's classic one, through ``NewEditorNote``.
"""

from __future__ import annotations

import json
import weakref
from collections.abc import Callable
from typing import Any

from aqt import mw

from . import runtime
from .stand_in import StandIn

ATTRIBUTE = "_snappy_audio_editor"


class NewEditorNote(StandIn):
    def __init__(self, editor: Any) -> None:
        self._editor = weakref.ref(editor)
        self.note: Any | None = None
        self.unsaved = False  # the page has changed a field, and Anki may not have stored it yet
        self.newest = _newest_note()  # of the collection, for the Add window
        self.added = 0  # a note that is new there, perhaps from this Add window
        self._known: list[str] = []  # the fields as the page has them
        self._due: list[str] = []  # what Anki has stored for this note, until we change it
        self._load = 0  # which of the page's notes ``note`` is
        self._writes = 0
        self._asked = 0
        self._waiting: dict[int, Callable[[], object]] = {}

    @property
    def web(self) -> Any:
        editor = self._editor()
        return None if editor is None else editor.web

    @property
    def parentWindow(self) -> Any:  # noqa: N802 - as Anki's editors call it
        editor = self._editor()
        return None if editor is None else editor.parentWindow

    @property
    def adding(self) -> bool:
        editor = self._editor()
        return editor is not None and editor.addMode

    @property
    def hidden(self) -> bool:
        """Anki's browser hides the editor when several cards are selected, and says nothing about the note."""
        return self.web is None or not self.web.isVisible()

    def when_current(self, work: Callable[[], object], *, typed: bool) -> None:
        if self.web is None:
            return  # its window has closed
        self._asked += 1
        self._waiting[self._asked] = work
        self.web.eval(f"__snappyN.ask({self._asked},{json.dumps(typed)})")

    def write(self) -> None:
        assert mw is not None and mw.col is not None and self.note is not None
        self._writes += 1
        self._due = []
        texts = {
            ord_: (known, value)
            for ord_, (value, known) in enumerate(zip(self.note.fields, self._known, strict=True))
            if value != known
        }
        changes = {ord_: mw.col.media.escape_media_filenames(value) for ord_, (_known, value) in texts.items()}
        self._known = list(self.note.fields)
        names = json.dumps(list(self.note.keys()))
        said = ",".join((str(self._writes), str(self._load), names, json.dumps(changes), json.dumps(texts)))
        self.web.eval(f"__snappyN.write({said})")

    def told(self, said: dict[str, Any]) -> None:
        """The page has another note, other fields, or answers a question."""
        from . import editor as editor_glue

        if self.web is None:
            return  # its window has closed
        fields = [str(text) for text in said["fields"]]
        # Anki's page can have the text of the note before in this one, and correct it a moment later: the note begins
        # anew then. What the user has typed or taken out is no such correction.
        corrected = self.note is not None and fields == self._due != self.note.fields and not said.get("typed")
        if said["load"] != self._load or self.note is None or corrected:
            if self.added and self.note is not None and self.note.mid == int(said["mid"]):
                _on_added(self.added)  # the page starts the next note once it has added one
            self._load, self._known = said["load"], fields
            self.note, stored = _note(int(said["id"]), int(said["mid"]), fields)
            self._due = [] if self.adding else stored
            if self.note is None:
                editor_glue.close(self)
            else:
                self.web.eval(editor_glue.on_will_load_note("", self.note, self))
        elif len(fields) != len(self.note.fields):  # one of the note before came late: Anki cannot store it now
            self.note = None
            editor_glue.close(self)
        elif said["writes"] == self._writes and fields != self.note.fields:
            self.note.fields[:] = self._known = fields
            self.unsaved = True
            editor_glue.on_field_changed_by_user(self.note)
            editor_glue.show_new_audio(self)
            saved(self)
        work = self._waiting.pop(said.get("answers", 0), None)
        if work is not None:
            work()


_open: weakref.WeakSet[NewEditorNote] = weakref.WeakSet()


def _note(note_id: int, notetype_id: int, fields: list[str]) -> tuple[Any | None, list[str]]:
    """The note as the page has it, and the fields that Anki has stored for it."""
    from anki.errors import NotFoundError
    from anki.models import NotetypeId
    from anki.notes import Note

    assert mw is not None and mw.col is not None
    try:
        note = mw.col.get_note(note_id) if note_id else Note(mw.col, NotetypeId(notetype_id))  # type: ignore[arg-type]
    except NotFoundError:
        return None, []  # deleted a moment ago
    stored = list(note.fields)
    if len(stored) != len(fields):
        return None, []  # its note type is being changed
    note.fields[:] = fields
    return note, stored


def _newest_note() -> int:
    assert mw is not None and mw.col is not None and mw.col.db is not None
    return int(mw.col.db.scalar("select max(id) from notes") or 0)


def is_new_editor(editor: Any) -> bool:
    from aqt import editor as anki

    kind = getattr(anki, "NewEditor", None)  # not in every Anki we support
    return kind is not None and isinstance(editor, kind)


def of(editor: Any) -> NewEditorNote | None:
    return getattr(editor, ATTRIBUTE, None) if is_new_editor(editor) else None


def on_editor_did_init(editor: Any) -> None:
    """The page of an editor is ready: a new one gets our script."""
    if not is_new_editor(editor) or editor.web is None:
        return
    note = NewEditorNote(editor)
    setattr(editor, ATTRIBUTE, note)
    _open.add(note)
    url = json.dumps(runtime.web_url("editor-svelte.js"))
    editor.web.eval(f"(s=>{{s.src={url};document.head.append(s)}})(document.createElement('script'))")


def on_operation(changes: Any) -> None:
    """Anki stored something, perhaps for a page: it names the window that is active by then, which may be any."""
    for editor in list(_open):
        if not editor.adding:
            saved(editor)
        elif changes.card and (newest := _newest_note()) > editor.newest:
            editor.newest = editor.added = newest


def _on_added(note_id: int) -> None:
    from anki.errors import NotFoundError
    from anki.notes import NoteId

    from . import trigger_hooks

    for editor in _open:
        editor.added = 0  # it is not from another Add window too
    assert mw is not None and mw.col is not None
    try:
        note = mw.col.get_note(NoteId(note_id))
    except NotFoundError:
        return
    trigger_hooks.on_note_added(note)


def saved(editor: NewEditorNote) -> None:
    """Triggers run once Anki has stored what the page changed (F-TRG-02): the page's word may come before or after."""
    from anki.errors import NotFoundError

    from . import trigger_hooks

    if not editor.unsaved or editor.adding or editor.note is None:
        return
    assert mw is not None and mw.col is not None
    try:
        stored = mw.col.get_note(editor.note.id)
    except NotFoundError:
        return
    if stored.fields == editor.note.fields:
        editor.unsaved = False
        trigger_hooks.on_note_edited(stored)
