"""Helpers for the persistent undo scenarios (F-HIS-02)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module


def persistent_undo_db_path(anki_mw) -> Path:
    return Path(anki_mw.addonManager.addonsFolder(ADDON_NUMERIC_ID)) / "user_files" / "persistent_undo.sqlite3"


def reset_persistent_undo_db(anki_mw) -> None:
    """Delete the journal; the worker closes its connection first, so the next use opens a new file."""
    runtime = import_runtime_addon_module(".runtime")
    if runtime._persistent_undo is not None:
        runtime._persistent_undo.close()
        runtime._persistent_undo = None
    db_path = persistent_undo_db_path(anki_mw)
    for path in (db_path, *(db_path.with_name(f"{db_path.name}-{suffix}") for suffix in ("journal", "shm", "wal"))):
        path.unlink(missing_ok=True)


def persistent_history_rows(anki_mw) -> list[dict[str, object]]:
    db_path = persistent_undo_db_path(anki_mw)
    if not db_path.is_file():
        return []
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "select id, status_summary, undone_at_ms, expired_at_ms from persistent_undo_operations order by id"
        ).fetchall()
    return [dict(row) for row in rows]
