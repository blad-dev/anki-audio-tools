"""Persistent undo (F-HIS-02): the original's SQLite journal and its undo chains, on a temp folder."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from snappy_audio_editor import persistent_undo
from snappy_audio_editor.operations import EditState
from snappy_audio_editor.persistent_undo import (
    Edit,
    Journal,
    PersistentUndo,
    Target,
    collection_id,
    restored_field_html,
    state_from_json,
    state_to_json,
)

# The original's schema (main:addon/anki_audio_quick_editor/persistent_history.py), column for column.
ORIGINAL_COLUMNS = [
    ("id", "INTEGER", 0),
    ("collection_id", "TEXT", 1),
    ("note_id", "INTEGER", 1),
    ("field_index", "INTEGER", 1),
    ("operation_type", "TEXT", 1),
    ("old_field_html", "TEXT", 1),
    ("new_field_html", "TEXT", 1),
    ("old_filename", "TEXT", 1),
    ("new_filename", "TEXT", 1),
    ("old_state_json", "TEXT", 1),
    ("new_state_json", "TEXT", 1),
    ("old_media_sha256", "TEXT", 1),
    ("old_media_size", "INTEGER", 1),
    ("new_media_sha256", "TEXT", 1),
    ("new_media_size", "INTEGER", 1),
    ("status_summary", "TEXT", 1),
    ("created_at_ms", "INTEGER", 1),
    ("undone_at_ms", "INTEGER", 0),
    ("expired_at_ms", "INTEGER", 0),
]


class Service:
    """A PersistentUndo whose results are collected instead of posted to Anki's main thread."""

    def __init__(self, db: Path) -> None:
        self.posted: list[Callable[[], None]] = []
        self.undo = PersistentUndo(db, self.posted.append)

    def run(self) -> None:
        self.undo.wait()
        while self.posted:
            self.posted.pop(0)()

    def chain(self, target: Target, limit: int = 100) -> list[str] | None:
        result: list[list[str] | None] = []
        self.undo.chain(
            target, limit, lambda rows: result.append(None if rows is None else [r.new_filename for r in rows])
        )
        self.run()
        return result[0]


@pytest.fixture
def media(tmp_path: Path) -> Path:
    folder = tmp_path / "collection.media"
    folder.mkdir()
    return folder


@pytest.fixture
def service(tmp_path: Path):
    svc = Service(tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3")
    yield svc
    svc.undo.close()


def _file(media: Path, name: str, content: bytes | None = None) -> str:
    (media / name).write_bytes(content if content is not None else name.encode() * 50)
    return name


def _html(name: str) -> str:
    return f"Prompt [sound:{name}]"


def _three_edits(service: Service, media: Path) -> None:
    """source.wav → a.mp3 (faster) → b.mp3 (volume up) → c.mp3 (slower), as one editor session records them."""
    names = [_file(media, n) for n in ("source.wav", "a.mp3", "b.mp3", "c.mp3")]
    states = [EditState(), EditState(1.5), EditState(1.5, 15.0), EditState(1.0, 15.0)]
    summaries = ["Increased speed to x1.5.", "Increased volume by 15 dB.", "Decreased speed to x1.5."]
    for index, summary in enumerate(summaries):
        service.undo.record(
            Edit(
                media_dir=media,
                note_id=7,
                ord=0,
                old_html=_html(names[index]),
                new_html=_html(names[index + 1]),
                old_filename=names[index],
                new_filename=names[index + 1],
                old_base="source.wav",
                new_base="source.wav",
                old_state=states[index],
                new_state=states[index + 1],
                summary=summary,
            )
        )
    service.run()


def test_the_database_has_the_original_schema(tmp_path: Path) -> None:
    db = tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3"
    journal = Journal(db)
    journal.recent_undoable("c", 1, 0, limit=1)
    journal.close()
    with closing(sqlite3.connect(db)) as connection:
        columns = [
            (row[1], row[2], row[3]) for row in connection.execute("pragma table_info(persistent_undo_operations)")
        ]
        meta = dict(connection.execute("select key, value from persistent_undo_meta").fetchall())
        indexes = [row[1] for row in connection.execute("pragma index_list(persistent_undo_operations)")]
    assert columns == ORIGINAL_COLUMNS
    assert meta == {"schema_version": "1"}
    assert "persistent_undo_latest_idx" in indexes


def test_an_edit_is_recorded_like_the_original_records_it(service: Service, media: Path, tmp_path: Path) -> None:
    _three_edits(service, media)
    with closing(sqlite3.connect(tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3")) as connection:
        connection.row_factory = sqlite3.Row
        row = dict(connection.execute("select * from persistent_undo_operations order by id limit 1").fetchone())
    source = (media / "source.wav").read_bytes()
    output = (media / "a.mp3").read_bytes()
    assert row["collection_id"] == hashlib.sha256(str(media.resolve()).encode()).hexdigest()
    assert (row["note_id"], row["field_index"], row["operation_type"]) == (7, 0, "standard-render")
    assert (row["old_field_html"], row["new_field_html"]) == (_html("source.wav"), _html("a.mp3"))
    assert (row["old_filename"], row["new_filename"]) == ("source.wav", "a.mp3")
    assert (row["old_media_sha256"], row["old_media_size"]) == (hashlib.sha256(source).hexdigest(), len(source))
    assert (row["new_media_sha256"], row["new_media_size"]) == (hashlib.sha256(output).hexdigest(), len(output))
    assert row["status_summary"] == "Increased speed to x1.5."
    assert abs(row["created_at_ms"] - time.time() * 1000) < 60_000
    assert (row["undone_at_ms"], row["expired_at_ms"]) == (None, None)
    assert json.loads(row["new_state_json"]) == {
        "left_trim_ms": 0,
        "remove_internal_pauses_enabled": False,
        "right_trim_ms": 0,
        "source_file": "source.wav",
        "speed": 1.5,
        "volume_db": 0.0,
    }


def test_the_chain_runs_newest_first_from_the_field_as_it_is(service: Service, media: Path) -> None:
    _three_edits(service, media)
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == ["c.mp3", "b.mp3", "a.mp3"]
    assert service.chain(Target(media, 7, 0, _html("c.mp3")), limit=2) == ["c.mp3", "b.mp3"]
    assert service.chain(Target(media, 7, 0, _html("c.mp3")), limit=0) == []
    assert service.chain(Target(media, 7, 0, "Other text [sound:c.mp3]")) == ["c.mp3", "b.mp3", "a.mp3"]
    assert service.chain(Target(media, 7, 0, _html("b.mp3"))) == []  # the newest row no longer applies
    assert service.chain(Target(media, 7, 1, _html("c.mp3"))) == []
    assert service.chain(Target(media, 8, 0, _html("c.mp3"))) == []


def test_the_chain_stops_where_the_old_media_is_gone_or_changed(service: Service, media: Path) -> None:
    _three_edits(service, media)
    (media / "a.mp3").write_bytes(b"changed")
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == ["c.mp3"]
    (media / "b.mp3").unlink()
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == []


def test_an_edit_whose_old_file_goes_while_it_is_recorded_is_passed_over(
    service: Service, media: Path, caplog, monkeypatch
) -> None:
    """There is nothing to go back to then, and that is no error."""
    caplog.set_level(logging.INFO)
    _file(media, "gone.mp3")
    _file(media, "new.mp3")
    load = persistent_undo._import_sqlite
    monkeypatch.setattr(
        persistent_undo, "_import_sqlite", lambda: ((media / "gone.mp3").unlink(missing_ok=True), load())[1]
    )
    service.undo.record(
        Edit(
            media_dir=media,
            note_id=7,
            ord=0,
            old_html=_html("gone.mp3"),
            new_html=_html("new.mp3"),
            old_filename="gone.mp3",
            new_filename="new.mp3",
            old_base="gone.mp3",
            new_base="gone.mp3",
            old_state=EditState(),
            new_state=EditState(1.5),
            summary="",
        )
    )
    assert service.chain(Target(media, 7, 0, _html("new.mp3"))) == []
    assert not [record for record in caplog.records if record.levelname == "ERROR"]
    (said,) = caplog.messages
    assert said.startswith("an edit has no persistent undo: ") and "gone.mp3" in said


def test_undone_rows_leave_the_chain(service: Service, media: Path, tmp_path: Path) -> None:
    _three_edits(service, media)
    rows: list = []
    service.undo.chain(Target(media, 7, 0, _html("c.mp3")), 2, lambda found: rows.extend(found or []))
    service.run()
    service.undo.mark_undone([row.id for row in rows])
    assert service.chain(Target(media, 7, 0, _html("a.mp3"))) == ["a.mp3"]
    journal = Journal(tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3")
    undone = [row[0] for row in journal._connect().execute("select undone_at_ms from persistent_undo_operations")]
    journal.close()
    assert undone[0] is None and all(abs(at - time.time() * 1000) < 60_000 for at in undone[1:])


def test_older_history_goes_on_behind_edits_undone_in_the_editor(service: Service, media: Path, tmp_path: Path) -> None:
    _three_edits(service, media)  # the last one is undone, then made again
    everything = service.chain(Target(media, 7, 0, _html("c.mp3"))) or []
    assert len(everything) == 3
    field = Target(media, 7, 0, _html("c.mp3"))
    service.undo.mark_edits(field, [("b.mp3", "c.mp3")], undone=True)
    assert service.chain(Target(media, 7, 0, _html("b.mp3"))) == everything[1:]
    journal = Journal(tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3")
    times = [row[0] for row in journal._connect().execute("select undone_at_ms from persistent_undo_operations")]
    journal.close()
    [at] = [each for each in times if each is not None]
    assert abs(at - time.time() * 1000) < 60_000
    service.undo.mark_edits(Target(media, 8, 0, ""), [("b.mp3", "c.mp3")], undone=False)  # another note
    service.undo.mark_edits(Target(media, 7, 1, ""), [("b.mp3", "c.mp3")], undone=False)  # another field
    assert service.chain(field) != everything
    service.undo.mark_edits(field, [("b.mp3", "c.mp3")], undone=False)
    assert service.chain(field) == everything


def test_a_failing_database_still_answers(service: Service, media: Path, monkeypatch, caplog) -> None:
    def broken(*_args: object, **_kwargs: object) -> list:
        raise OSError("the disk is gone")

    monkeypatch.setattr(service.undo._journal, "recent_undoable", broken)
    answers: list[object] = []
    service.undo.chain(Target(media, 7, 0, _html("a.mp3")), 5, answers.append)
    service.run()
    assert answers == [None]
    assert "persistent undo failed" in caplog.text


def test_restored_field_html_prefers_the_recorded_html_and_else_swaps_the_reference(
    service: Service, media: Path
) -> None:
    _three_edits(service, media)
    rows: list = []
    service.undo.chain(Target(media, 7, 0, _html("c.mp3")), 1, lambda found: rows.extend(found or []))
    service.run()
    assert restored_field_html(_html("c.mp3"), rows[0]) == _html("b.mp3")
    assert restored_field_html("Edited <b>text</b> [sound:c.mp3] x", rows[0]) == "Edited <b>text</b> [sound:b.mp3] x"
    assert restored_field_html("[sound:other.mp3]", rows[0]) is None
    assert restored_field_html("no audio", rows[0]) is None


def _two_file_edits(service: Service, media: Path) -> str:
    """a.mp3 → a1.mp3, then x.ogg → x1.mp3, then a1.mp3 → a2.mp3 in one field (SPEC C8); the field's HTML now."""
    names = {n: _file(media, n) for n in ("a.mp3", "a1.mp3", "a2.mp3", "x.ogg", "x1.mp3")}
    fields = ["[sound:a.mp3] and [sound:x.ogg]", "[sound:a1.mp3] and [sound:x.ogg]"]
    fields += ["[sound:a1.mp3] and [sound:x1.mp3]", "[sound:a2.mp3] and [sound:x1.mp3]"]
    steps = [("a.mp3", "a1.mp3", "a.mp3"), ("x.ogg", "x1.mp3", "x.ogg"), ("a1.mp3", "a2.mp3", "a.mp3")]
    for index, (old, new, base) in enumerate(steps):
        service.undo.record(
            Edit(
                media_dir=media,
                note_id=7,
                ord=0,
                old_html=fields[index],
                new_html=fields[index + 1],
                old_filename=names[old],
                new_filename=names[new],
                old_base=base,
                new_base=base,
                old_state=EditState(),
                new_state=EditState(1.5),
                summary=f"Edited {old}.",
            )
        )
    service.run()
    return fields[-1]


def test_each_file_of_a_field_has_its_own_chain(service: Service, media: Path) -> None:
    # SPEC C8: a file's history is the chain of old_filename → new_filename rows in its note and field.
    html = _two_file_edits(service, media)
    assert service.chain(Target(media, 7, 0, html, 0)) == ["a2.mp3", "a1.mp3"]
    assert service.chain(Target(media, 7, 0, html, 1)) == ["x1.mp3"]
    assert service.chain(Target(media, 7, 0, html, 0), limit=1) == ["a2.mp3"]
    assert service.chain(Target(media, 7, 0, html, 2)) == []
    moved = "[sound:x1.mp3] then [sound:a2.mp3]"  # the files swapped places by hand
    assert service.chain(Target(media, 7, 0, moved, 1)) == ["a2.mp3", "a1.mp3"]


def test_a_row_of_no_file_in_the_field_still_ends_every_chain(service: Service, media: Path) -> None:
    _two_file_edits(service, media)
    assert service.chain(Target(media, 7, 0, "[sound:a1.mp3] and [sound:x1.mp3]", 1)) == []


def test_restoring_one_file_keeps_the_later_edit_of_the_other(service: Service, media: Path) -> None:
    html = _two_file_edits(service, media)
    rows: list = []
    service.undo.chain(Target(media, 7, 0, html, 1), 1, lambda found: rows.extend(found or []))
    service.run()
    assert restored_field_html(html, rows[0]) == "[sound:a2.mp3] and [sound:x.ogg]"


def test_results_reach_the_main_thread_only_through_post(service: Service, media: Path) -> None:
    _file(media, "a.mp3")
    seen: list[object] = []
    service.undo.chain(Target(media, 7, 0, _html("a.mp3")), 100, seen.append)
    service.undo.wait()
    assert seen == []
    service.run()
    assert seen == [[]]


def test_without_sqlite_nothing_is_recorded_and_the_chain_is_none(
    service: Service, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing() -> None:
        raise ImportError("no sqlite3")

    monkeypatch.setattr(persistent_undo, "_import_sqlite", missing)
    _three_edits(service, media)
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            '{"left_trim_ms":0,"remove_internal_pauses_enabled":false,"right_trim_ms":0,'
            '"source_file":"s.wav","speed":1.5,"volume_db":-15.0}',
            ("s.wav", EditState(1.5, -15.0)),
        ),
        ("{}", ("old.mp3", EditState())),
        ("[1]", ("old.mp3", EditState())),
        ("not json", ("old.mp3", EditState())),
        # The original's trims have no v2 state: start fresh from the restored file.
        ('{"source_file":"s.wav","speed":1.5,"volume_db":0,"left_trim_ms":120}', ("old.mp3", EditState())),
        ('{"source_file":"s.wav","speed":1.5,"volume_db":0,"right_trim_ms":120}', ("old.mp3", EditState())),
        ('{"source_file":"s.wav"}', ("s.wav", EditState())),
        (
            '{"source_file":"s.wav","speed":1.5,"remove_internal_pauses_enabled":true}',
            ("s.wav", EditState(1.5, 0.0, ())),
        ),
    ],
)
def test_states_written_by_the_original_are_read(raw: str, expected: tuple[str, EditState]) -> None:
    assert state_from_json(raw, "old.mp3") == expected


def test_state_json_is_written_as_the_original_does() -> None:
    assert state_to_json("s.wav", EditState(1.5, 15.0)) == (
        '{"left_trim_ms":0,"remove_internal_pauses_enabled":false,"right_trim_ms":0,"source_file":"s.wav",'
        '"speed":1.5,"volume_db":15.0}'
    )
    pauses = (("min_silence_seconds", 0.3), ("algorithm", "silencedetect"))
    assert state_to_json("s.wav", EditState(1.0, 0.0, pauses)) == (
        '{"left_trim_ms":0,"pauses":{"algorithm":"silencedetect","min_silence_seconds":0.3},'
        '"remove_internal_pauses_enabled":true,"right_trim_ms":0,"source_file":"s.wav","speed":1.0,"volume_db":0.0}'
    )


def test_state_json_round_trips() -> None:
    raw = state_to_json("s.wav", EditState(2.25, 15.0))
    assert state_from_json(raw, "x.mp3") == ("s.wav", EditState(2.25, 15.0))


def test_a_state_with_shortened_pauses_keeps_their_settings_and_the_originals_flag() -> None:
    pauses = (("algorithm", "silencedetect"), ("min_silence_seconds", 0.3))
    raw = state_to_json("s.wav", EditState(1.5, 0.0, pauses))
    assert json.loads(raw)["remove_internal_pauses_enabled"] is True
    assert state_from_json(raw, "x.mp3") == ("s.wav", EditState(1.5, 0.0, pauses))


def test_undo_of_an_edit_that_became_the_base_goes_back_to_the_base_before(service: Service, media: Path) -> None:
    # Faster, then Denoise: undoing the Denoise must leave the next Faster to the source, not to the faster file.
    for name in ("source.wav", "a.mp3", "b.mp3"):
        _file(media, name)
    service.undo.record(
        Edit(
            media_dir=media,
            note_id=7,
            ord=0,
            old_html=_html("a.mp3"),
            new_html=_html("b.mp3"),
            old_filename="a.mp3",
            new_filename="b.mp3",
            old_base="source.wav",
            new_base="b.mp3",
            old_state=EditState(1.5),
            new_state=EditState(),
            summary="Cleaned.",
        )
    )
    service.run()
    with closing(sqlite3.connect(media.parent / "addon" / "user_files" / "persistent_undo.sqlite3")) as connection:
        rows = connection.execute("select old_state_json, new_state_json from persistent_undo_operations")
        old, new = rows.fetchone()
    assert state_from_json(old, "a.mp3") == ("source.wav", EditState(1.5))
    assert state_from_json(new, "b.mp3") == ("b.mp3", EditState())


def test_collection_id_is_the_sha256_of_the_resolved_media_folder(media: Path) -> None:
    assert collection_id(media / ".." / media.name) == hashlib.sha256(str(media.resolve()).encode()).hexdigest()


def _edit(media: Path, old: str, new: str, note_id: int = 7) -> Edit:
    return Edit(
        media_dir=media,
        note_id=note_id,
        ord=0,
        old_html=_html(old),
        new_html=_html(new),
        old_filename=old,
        new_filename=new,
        old_base=old,
        new_base=old,
        old_state=EditState(),
        new_state=EditState(1.5),
        summary="",
    )


def test_nothing_older_than_an_edit_that_cannot_be_undone_is_offered(service: Service, media: Path) -> None:
    """Also when the field had the same file before that edit already."""
    for name in ("x.mp3", "a.mp3", "b.mp3"):
        _file(media, name)
    for old, new in (("x.mp3", "a.mp3"), ("a.mp3", "b.mp3"), ("b.mp3", "a.mp3")):
        service.undo.record(_edit(media, old, new))
    service.run()
    _file(media, "b.mp3", b"changed since")
    assert service.chain(Target(media, 7, 0, _html("a.mp3"))) == []


def test_an_edit_that_could_not_be_undone_is_not_recorded(service: Service, media: Path, tmp_path: Path, caplog):
    """Of a note that is not in the collection yet, or whose new file is gone already."""
    _file(media, "a.mp3")
    _file(media, "b.mp3")
    service.undo.record(_edit(media, "a.mp3", "b.mp3", note_id=0))
    service.undo.record(_edit(media, "a.mp3", "gone.mp3"))
    assert service.chain(Target(media, 7, 0, _html("gone.mp3"))) == []
    with closing(sqlite3.connect(tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3")) as connection:
        assert connection.execute("select count(*) from persistent_undo_operations").fetchone() == (0,)
    assert caplog.messages == []


def test_a_long_file_is_compared_whole(media: Path) -> None:
    content = b"x" * (2 * 1024 * 1024 + 7)
    _file(media, "long.wav", content)
    assert persistent_undo.fingerprint(media / "long.wav") == (hashlib.sha256(content).hexdigest(), len(content))


def test_the_chain_stops_at_media_that_cannot_be_read(
    service: Service, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _three_edits(service, media)

    def locked(_path: Path) -> tuple[str, int]:
        raise PermissionError("another program has it open")

    monkeypatch.setattr(persistent_undo, "fingerprint", locked)
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == []


def test_the_originals_history_is_taken_over_behind_the_worker(service: Service, media: Path, tmp_path: Path) -> None:
    theirs = Service(tmp_path / "theirs.sqlite3")
    _three_edits(theirs, media)
    theirs.undo.close()
    service.undo.copy_from(tmp_path / "theirs.sqlite3")
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == ["c.mp3", "b.mp3", "a.mp3"]


def test_work_that_fails_is_logged_and_the_next_still_runs(service: Service, media: Path, tmp_path: Path, caplog):
    (tmp_path / "broken.sqlite3").write_text("no database, but long enough to be looked at" * 40, encoding="utf-8")
    service.undo.copy_from(tmp_path / "broken.sqlite3")
    _three_edits(service, media)
    assert service.chain(Target(media, 7, 0, _html("a.mp3")), limit=1) == []
    assert service.chain(Target(media, 7, 0, _html("c.mp3")), limit=1) == ["c.mp3"]
    assert caplog.messages == ["persistent undo failed"]
    assert not list((tmp_path / "addon" / "user_files").glob("*.damaged")), "the damaged file was not ours"


def _workers() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "snappy-persistent-undo"]


def test_closing_ends_the_worker_and_lets_go_of_the_file(service: Service, media: Path, tmp_path: Path) -> None:
    """Anki must be able to end, and Windows to delete the folder; the next profile uses the history again."""
    _three_edits(service, media)
    assert [thread.daemon for thread in _workers()] == [True]
    service.undo.close()
    assert _workers() == []
    if sys.platform == "linux":
        opened = [str(link.readlink()) for link in Path("/proc/self/fd").iterdir() if link.is_symlink()]
        assert not [path for path in opened if path.startswith(str(tmp_path))]
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == ["c.mp3", "b.mp3", "a.mp3"]


def test_a_closed_journal_opens_again(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "undo.sqlite3")
    for _ in range(2):
        assert journal.recent_undoable("c", 1, 0, limit=1) == []
        journal.close()


def test_a_journal_that_cannot_be_looked_at_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another program holds it: that says nothing about its content."""
    path = tmp_path / "undo.sqlite3"
    path.write_bytes(b"held")

    def held(_journal: Journal) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Journal, "_connect", held)
    assert Journal(path).put_aside(sqlite3.DatabaseError("malformed")) is False
    assert path.read_bytes() == b"held"


def test_a_damaged_journal_is_put_aside_for_a_new_one(service: Service, media: Path, tmp_path: Path, caplog) -> None:
    """It was never replaced: no edit could be undone after a restart any more, for good."""
    path = tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"this is no database" * 100)
    _three_edits(service, media)
    assert service.chain(Target(media, 7, 0, _html("c.mp3"))) == ["c.mp3", "b.mp3", "a.mp3"]  # the first one, too
    assert caplog.messages == ["the history of edits is damaged: a new one begins"]
    assert path.with_suffix(".damaged").read_bytes().startswith(b"this is no database")


def test_a_journal_damaged_inside_is_put_aside_too(service: Service, media: Path, tmp_path: Path) -> None:
    """It opens well then, and each reading and writing fails."""
    _three_edits(service, media)
    service.undo.close()
    path = tmp_path / "addon" / "user_files" / "persistent_undo.sqlite3"
    with closing(sqlite3.connect(path)) as journal:
        size = journal.execute("pragma page_size").fetchone()[0]
        find = "select rootpage from sqlite_master where name = 'persistent_undo_operations'"
        start = (journal.execute(find).fetchone()[0] - 1) * size
    content = path.read_bytes()
    path.write_bytes(content[:start] + b"\xff" * size + content[start + size :])
    _three_edits(service, media)
    assert service.chain(Target(media, 7, 0, _html("c.mp3")))
    assert path.with_suffix(".damaged").exists()
