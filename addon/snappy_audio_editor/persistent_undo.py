"""Persistent undo (F-HIS-02): the original's SQLite journal, kept on one worker thread.

The schema, the rows and the chain rules are the original's, so its `persistent_undo.sqlite3` can be
copied in (D14). Every database access and media hash runs on the worker thread; results reach Anki's
main thread only through ``post`` (P7). Pure: no Anki imports.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .operations import EditState
from .records import Record
from .sound_refs import replace_sound_reference, safe_media_basename, supported_sound_references

DB_FILENAME = "persistent_undo.sqlite3"
SCHEMA_VERSION = 1
STANDARD_RENDER = "standard-render"
MAX_RECENT = 100

log = logging.getLogger(__name__)

_COLUMNS = (
    "id",
    "collection_id",
    "note_id",
    "field_index",
    "operation_type",
    "old_field_html",
    "new_field_html",
    "old_filename",
    "new_filename",
    "old_state_json",
    "new_state_json",
    "old_media_sha256",
    "old_media_size",
    "new_media_sha256",
    "new_media_size",
    "status_summary",
    "created_at_ms",
    "undone_at_ms",
    "expired_at_ms",
)

_SAME = ("collection_id", "note_id", "field_index", "old_filename", "new_filename", "created_at_ms")

_SCHEMA = (
    """
    create table if not exists persistent_undo_meta (
        key text primary key,
        value text not null
    )
    """,
    """
    create table if not exists persistent_undo_operations (
        id integer primary key autoincrement,
        collection_id text not null,
        note_id integer not null,
        field_index integer not null,
        operation_type text not null,
        old_field_html text not null,
        new_field_html text not null,
        old_filename text not null,
        new_filename text not null,
        old_state_json text not null,
        new_state_json text not null,
        old_media_sha256 text not null,
        old_media_size integer not null,
        new_media_sha256 text not null,
        new_media_size integer not null,
        status_summary text not null,
        created_at_ms integer not null,
        undone_at_ms integer,
        expired_at_ms integer
    )
    """,
    """
    create index if not exists persistent_undo_latest_idx
    on persistent_undo_operations (
        collection_id, note_id, field_index, expired_at_ms, undone_at_ms, id
    )
    """,
)


class Row(Record):
    """One row of `persistent_undo_operations`."""

    __slots__ = _COLUMNS
    id: int
    collection_id: str
    note_id: int
    field_index: int
    operation_type: str
    old_field_html: str
    new_field_html: str
    old_filename: str
    new_filename: str
    old_state_json: str
    new_state_json: str
    old_media_sha256: str
    old_media_size: int
    new_media_sha256: str
    new_media_size: int
    status_summary: str
    created_at_ms: int
    undone_at_ms: int | None
    expired_at_ms: int | None

    def __init__(self, values: Iterable[Any]) -> None:
        for name, value in zip(_COLUMNS, values, strict=True):
            setattr(self, name, value)


class Target(Record):
    """A file of a field as the editor shows it: the chain starts from this HTML.

    ``file`` is the file's position among the field's supported files (SPEC C8).
    """

    __slots__ = ("field_html", "file", "media_dir", "note_id", "ord")

    def __init__(self, media_dir: Path, note_id: int, ord: int, field_html: str, file: int = 0) -> None:
        self.media_dir = media_dir
        self.note_id = note_id
        self.ord = ord
        self.field_html = field_html
        self.file = file


class Edit(Record):
    """A finished editor edit, to record as one row."""

    __slots__ = (
        "media_dir",
        "new_base",
        "new_filename",
        "new_html",
        "new_state",
        "note_id",
        "old_base",
        "old_filename",
        "old_html",
        "old_state",
        "ord",
        "summary",
    )

    def __init__(
        self,
        *,
        media_dir: Path,
        note_id: int,
        ord: int,
        old_html: str,
        new_html: str,
        old_filename: str,
        new_filename: str,
        old_base: str,
        new_base: str,
        old_state: EditState,
        new_state: EditState,
        summary: str,
    ) -> None:
        self.media_dir = media_dir
        self.note_id = note_id
        self.ord = ord
        self.old_html = old_html
        self.new_html = new_html
        self.old_filename = old_filename
        self.new_filename = new_filename
        self.old_base = old_base  # the file ``old_state`` is rendered from
        self.new_base = new_base
        self.old_state = old_state
        self.new_state = new_state
        self.summary = summary


def _import_sqlite() -> Any:
    import sqlite3

    return sqlite3


class Journal:
    """The SQLite file; used on one thread only (sqlite3 connections are bound to their thread)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._connection: Any = None

    def _connect(self) -> Any:
        if self._connection is None:
            sqlite = _import_sqlite()
            self._connection = self._open(sqlite)
        return self._connection

    def put_aside(self, error: Exception) -> bool:
        """After ``error``, and if this file is damaged: the next work begins a new one. Not when another program holds
        it, the disk is full, or the damaged file is the one to copy from."""
        sqlite = _import_sqlite()
        if type(error) is not sqlite.DatabaseError or self._sound(sqlite):
            return False
        self.close()
        self._path.replace(self._path.with_suffix(".damaged"))
        return True

    def _sound(self, sqlite: Any) -> bool:
        try:
            return bool(self._connect().execute("pragma quick_check(1)").fetchone()[0] == "ok")
        except sqlite.OperationalError:
            return True  # as far as one can tell
        except sqlite.DatabaseError:
            return False

    def _open(self, sqlite: Any) -> Any:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite.connect(self._path)
        try:
            with connection:
                for statement in _SCHEMA:
                    connection.execute(statement)
                connection.execute(
                    "insert into persistent_undo_meta (key, value) values ('schema_version', ?)"
                    " on conflict(key) do update set value = excluded.value",
                    (str(SCHEMA_VERSION),),
                )
        except sqlite.Error:
            connection.close()  # Windows would not let it be moved
            raise
        return connection

    def append(self, values: dict[str, Any]) -> int:
        connection = self._connect()
        names = ", ".join(values)
        with connection:
            cursor = connection.execute(
                f"insert into persistent_undo_operations ({names}) values ({', '.join('?' * len(values))})",
                tuple(values.values()),
            )
        return int(cursor.lastrowid)

    def recent_undoable(self, collection: str, note_id: int, field_index: int, *, limit: int) -> list[Row]:
        rows = (
            self._connect()
            .execute(
                f"select {', '.join(_COLUMNS)} from persistent_undo_operations"
                " where collection_id = ? and note_id = ? and field_index = ?"
                " and undone_at_ms is null and expired_at_ms is null order by id desc limit ?",
                (collection, note_id, field_index, max(0, limit)),
            )
            .fetchall()
        )
        return [Row(row) for row in rows]

    def mark_undone(self, ids: list[int], at_ms: int) -> None:
        connection = self._connect()
        with connection:
            connection.executemany(
                "update persistent_undo_operations set undone_at_ms = ? where id = ?", [(at_ms, i) for i in ids]
            )

    def mark_edits(
        self, collection: str, place: tuple[int, int], edits: list[tuple[str, str]], at_ms: int | None
    ) -> None:
        """Mark the edits of a note's field, by their old and new files, as undone at ``at_ms``, or as made again."""
        connection = self._connect()
        with connection:
            connection.executemany(
                "update persistent_undo_operations set undone_at_ms = ? where collection_id = ? and note_id = ?"
                " and field_index = ? and old_filename = ? and new_filename = ?",
                [(at_ms, collection, *place, *edit) for edit in edits],
            )

    def copy_from(self, other: Path) -> None:
        """Take over the rows of ``other``, a journal of the original's (D14), that are not here yet. All are in the
        order they were made in; of the same time, those here are the newer ones."""
        connection = self._connect()
        table, names = "persistent_undo_operations", ", ".join(_COLUMNS)
        connection.execute("attach database ? as original", (str(other),))
        try:
            with connection:
                newest = connection.execute(f"select coalesce(max(id), 0) from original.{table}").fetchone()[0]
                # In two steps, for no two rows may have one id in between.
                connection.execute(f"update main.{table} set id = -id - ?", (newest,))
                connection.execute(f"update main.{table} set id = -id")
                same = " and ".join(f"ours.{name} is theirs.{name}" for name in _SAME)
                connection.execute(
                    f"insert into main.{table} ({names}) select {names} from original.{table} as theirs"
                    f" where not exists (select 1 from main.{table} as ours where {same})"
                )
                order = f"select id, row_number() over (order by created_at_ms, id) as place from main.{table}"
                connection.execute(f"create temp table places as {order}")
                connection.execute("create unique index temp.places_id on places (id)")
                place = "(select place from places where places.id = "
                connection.execute(f"update main.{table} set id = -{place}main.{table}.id)")
                connection.execute(f"update main.{table} set id = -id")
                connection.execute("drop table temp.places")
        finally:
            connection.execute("detach database original")

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None


def collection_id(media_dir: Path) -> str:
    """The original's collection identity: the SHA-256 of the resolved media folder path."""
    return hashlib.sha256(str(media_dir.resolve()).encode("utf-8")).hexdigest()


def fingerprint(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def _media_path(media_dir: Path, filename: str) -> Path | None:
    path = media_dir / safe_media_basename(filename)
    return path if path.is_file() else None


def state_to_json(base_filename: str, state: EditState) -> str:
    """The original's AudioEditState JSON, so either version can read the other's rows."""
    return json.dumps(
        {
            "left_trim_ms": 0,
            "remove_internal_pauses_enabled": state.pauses is not None,
            "right_trim_ms": 0,
            "source_file": base_filename,
            "speed": state.speed,
            "volume_db": state.volume_db,
            **({"pauses": dict(state.pauses)} if state.pauses else {}),  # ours; the original takes the saved settings
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def state_from_json(raw: str, restored_filename: str) -> tuple[str, EditState]:
    """Base file and state to keep editing from; a fresh start from the restored file when v2 can't."""
    fresh = (restored_filename, EditState())
    try:
        payload = json.loads(raw)
    except ValueError:
        return fresh
    if not isinstance(payload, dict) or not isinstance(payload.get("source_file"), str):
        return fresh
    if payload.get("left_trim_ms") or payload.get("right_trim_ms"):
        return fresh
    own = payload.get("pauses")
    pauses = tuple(own.items()) if isinstance(own, dict) else ()
    cut = pauses if payload.get("remove_internal_pauses_enabled") else None
    try:
        state = EditState(float(payload.get("speed", 1.0)), float(payload.get("volume_db", 0.0)), cut)
        return payload["source_file"], state
    except (TypeError, ValueError):
        return fresh


def restored_field_html(field_html: str, row: Row) -> str | None:
    """The field after undoing ``row``, or None if the field does not show the row's new file."""
    if field_html == row.new_field_html:
        return row.old_field_html
    for ref in supported_sound_references(field_html):
        if _same_file(ref.filename, row.new_filename):
            return replace_sound_reference(field_html, ref, row.old_filename)
    return None


def _same_file(a: str, b: str) -> bool:
    return safe_media_basename(a) == safe_media_basename(b)


def _old_media_matches(media_dir: Path, row: Row) -> bool:
    path = _media_path(media_dir, row.old_filename)
    try:
        return path is not None and fingerprint(path) == (row.old_media_sha256, row.old_media_size)
    except OSError:
        return False


class PersistentUndo:
    """The journal behind a worker thread: calls queue work and return at once."""

    def __init__(self, db_path: Path, post: Callable[[Callable[[], None]], None]) -> None:
        self._journal = Journal(db_path)
        self._post = post
        self._queue: queue.SimpleQueue[Callable[[], None] | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None

    def record(self, edit: Edit) -> None:
        self._submit(lambda: self._record(edit))

    def chain(self, target: Target, limit: int, done: Callable[[list[Row] | None], None]) -> None:
        """The undoable rows from ``target``'s field, newest first, or None without SQLite; ``done`` gets them."""

        def run() -> None:
            rows: list[Row] | None = None
            try:
                rows = self._chain(target, limit)
            finally:  # the editor waits for an answer, also when the database fails
                self._post(lambda: done(rows))

        self._submit(run)

    def mark_undone(self, ids: list[int]) -> None:
        at_ms = int(time.time() * 1000)
        self._submit(lambda: self._journal.mark_undone(ids, at_ms))

    def mark_edits(self, target: Target, edits: list[tuple[str, str]], *, undone: bool) -> None:
        """The editor's own Undo or Redo went over ``edits`` (old file, new file): older history goes on behind them."""
        at_ms = int(time.time() * 1000) if undone else None
        place = (target.note_id, target.ord)
        self._submit(lambda: self._journal.mark_edits(collection_id(target.media_dir), place, edits, at_ms))

    def copy_from(self, other: Path) -> None:
        self._submit(lambda: self._journal.copy_from(other))

    def wait(self) -> None:
        """Block until the work queued so far has run (tests and shutdown)."""
        if self._thread is None:
            return
        finished = threading.Event()
        self._submit(finished.set)
        finished.wait()

    def close(self) -> None:
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join()
            self._thread = None

    def _submit(self, work: Callable[[], None]) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="snappy-persistent-undo", daemon=True)
            self._thread.start()
        self._queue.put(work)

    def _run(self) -> None:
        try:
            while (work := self._queue.get()) is not None:
                try:
                    self._do(work)
                except Exception:
                    log.exception("persistent undo failed")
        finally:
            self._journal.close()

    def _do(self, work: Callable[[], None]) -> None:
        try:
            work()
        except Exception as error:
            if not self._journal.put_aside(error):
                raise
            log.exception("the history of edits is damaged: a new one begins")
            work()

    def _record(self, edit: Edit) -> None:
        if edit.note_id <= 0:
            return  # a note that is not in the collection yet has no history to come back to
        old_path = _media_path(edit.media_dir, edit.old_filename)
        new_path = _media_path(edit.media_dir, edit.new_filename)
        if old_path is None or new_path is None:
            return
        try:
            _import_sqlite()
        except ImportError:
            return
        try:
            old_sha, old_size = fingerprint(old_path)
            new_sha, new_size = fingerprint(new_path)
        except FileNotFoundError as gone:
            log.info("an edit has no persistent undo: %s", gone)  # deleted since; there is nothing to go back to
            return
        self._journal.append(
            {
                "collection_id": collection_id(edit.media_dir),
                "note_id": edit.note_id,
                "field_index": edit.ord,
                "operation_type": STANDARD_RENDER,
                "old_field_html": edit.old_html,
                "new_field_html": edit.new_html,
                "old_filename": edit.old_filename,
                "new_filename": edit.new_filename,
                "old_state_json": state_to_json(edit.old_base, edit.old_state),
                "new_state_json": state_to_json(edit.new_base, edit.new_state),
                "old_media_sha256": old_sha,
                "old_media_size": old_size,
                "new_media_sha256": new_sha,
                "new_media_size": new_size,
                "status_summary": edit.summary,
                "created_at_ms": int(time.time() * 1000),
            }
        )

    def _chain(self, target: Target, limit: int) -> list[Row] | None:
        try:
            _import_sqlite()
        except ImportError:
            return None
        if target.note_id <= 0:
            return []
        # Each file's rows chain old_filename → new_filename (SPEC C8): a row belongs to the file whose name so far
        # is its new_filename. A row of no file in the field ends every chain, as the original's one chain ended.
        names = [ref.filename for ref in supported_sound_references(target.field_html)]
        if not 0 <= target.file < len(names):
            return []
        limit = min(MAX_RECENT, max(0, limit))
        collection = collection_id(target.media_dir)
        rows = self._journal.recent_undoable(collection, target.note_id, target.ord, limit=limit * len(names))
        chain: list[Row] = []
        html = target.field_html
        for row in rows:
            owner = next((index for index, name in enumerate(names) if _same_file(name, row.new_filename)), None)
            if owner is None:
                break
            names[owner] = row.old_filename
            if owner != target.file:
                continue
            restored = restored_field_html(html, row)
            if restored is None or not _old_media_matches(target.media_dir, row):
                break
            chain.append(row)
            html = restored
        return chain[:limit]
