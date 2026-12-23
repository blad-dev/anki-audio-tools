"""Per-file edit state, base file, history and stale checks; pure (SPEC §5.2, F-FLD-04, F-OPS-22, F-HIS-01)."""

from __future__ import annotations

from collections.abc import Callable

from .l10n import tr
from .operations import EditState
from .records import Record

MIN_HISTORY_SIZE = 1
MAX_HISTORY_SIZE = 100
DEFAULT_HISTORY_SIZE = 100

ORIGINAL_AUDIO = tr("Original audio.")
_EMPTY_LABEL = {"undo": tr("Previous edit"), "redo": tr("Restored edit")}
_STATUS = {"undo": tr("Undid: {0}"), "redo": tr("Redid: {0}")}


def normalize_history_size(value: object) -> int:
    """`editor_history_size` clamped to 1–100; anything unusable means the default (the original's rule)."""
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return DEFAULT_HISTORY_SIZE
    try:
        parsed = int(value)
    except ValueError:
        return DEFAULT_HISTORY_SIZE
    return min(MAX_HISTORY_SIZE, max(MIN_HISTORY_SIZE, parsed))


class HistoryEntry(Record):
    """A file the field showed, with what re-renders it: base file and edit state."""

    __slots__ = ("base_filename", "filename", "state", "summary")

    def __init__(self, base_filename: str, filename: str, state: EditState, summary: str) -> None:
        self.base_filename = base_filename
        self.filename = filename
        self.state = state
        self.summary = summary


class FieldSession:
    """One audio file of a field: several files in a field each get one (SPEC C8)."""

    __slots__ = (
        "_generation",
        "_pending",
        "base_filename",
        "copies",
        "current_filename",
        "history_size",
        "index",
        "mtime_ns",
        "note_id",
        "ord",
        "persistent",
        "redo",
        "state",
        "summary",
        "undo",
    )

    def __init__(self, note_id: int, ord: int, base_filename: str, index: int = 0) -> None:
        self.note_id = note_id
        self.ord = ord
        self.index = index
        self.base_filename = base_filename
        self.current_filename = base_filename
        self.state = EditState()
        self.summary = ""
        # What Copy Region cut out of it, to keep the next one behind them (SPEC C14).
        self.copies: set[str] = set()
        self.undo: list[HistoryEntry] = []
        self.redo: list[HistoryEntry] = []
        self.history_size = DEFAULT_HISTORY_SIZE
        # Labels of the persistent undo chain (F-HIS-02), newest first; used while `undo` is empty.
        self.persistent: list[str] = []
        # The current file's mtime when this session last saw it; None until known (F-HIS-01).
        self.mtime_ns: int | None = None
        self._generation = 0
        # Running edits by generation: the state they render, and whether their file becomes the new base.
        self._pending: dict[int, tuple[EditState, bool]] = {}

    @property
    def key(self) -> str:
        """The engine's field key: a newer job for the same key cancels the older one."""
        return f"{self.note_id}:{self.ord}:{self.index}"

    @property
    def busy(self) -> bool:
        return bool(self._pending)

    def begin_edit(self, new_state: EditState, *, new_base: bool = False) -> int:
        """Start an edit; ``new_base`` for a transform (convert, compress), whose file is the base of later
        edits (F-OPS-06)."""
        self._generation += 1
        self._pending = {self._generation: (new_state, new_base)}
        return self._generation

    def is_current(self, generation: int) -> bool:
        return generation == self._generation and generation in self._pending

    def finish(self, generation: int, filename: str, summary: str) -> None:
        """The edit's file is in the field: the old one goes on the undo stack, and redo is gone."""
        self._push(self.undo, self._entry())
        self.redo.clear()
        self.persistent = []
        self.state, new_base = self._pending.pop(generation)
        if new_base:
            self.base_filename = filename
        self.current_filename = filename
        self.summary = summary

    def abandon(self, generation: int) -> None:
        self._pending.pop(generation, None)

    def cancel(self) -> None:
        """Make any running edit stale: the editor moved on, so its result is neither copied nor shown."""
        self._pending = {}
        self._generation += 1

    def sync(self, filename: str, mtime_ns: int | None) -> bool:
        """Check the field's file before a command; True if it changed outside the add-on and the history reset.

        F-HIS-01: another file in the field, or the same file with a new mtime, starts afresh from that file.
        """
        changed = filename != self.current_filename or (self.mtime_ns is not None and mtime_ns != self.mtime_ns)
        self.mtime_ns = mtime_ns
        if not changed:
            return False
        self.cancel()
        self.undo.clear()
        self.redo.clear()
        self.persistent = []
        self.base_filename = self.current_filename = filename
        self.state = EditState()
        self.summary = ""
        return True

    def jump(self, direction: str, steps: int) -> str | None:
        """Undo or redo ``steps`` entries; the status text, or None (nothing changed) if there are fewer."""
        if direction not in _STATUS:
            return None
        source, target = (self.undo, self.redo) if direction == "undo" else (self.redo, self.undo)
        if steps < 1 or len(source) < steps:
            return None
        for _ in range(steps):
            self._push(target, self._entry())
            entry = source.pop()
            self._show(entry.filename, entry.base_filename, entry.state, entry.summary)
        return _STATUS[direction].format(self.summary)

    def names(self, direction: str, steps: int) -> list[str]:
        """The files ``jump`` passes, from the one shown now to the one shown then; none if it would do nothing."""
        source = {"undo": self.undo, "redo": self.redo}.get(direction, [])
        if steps < 1 or len(source) < steps:
            return []
        return [self.current_filename, *(entry.filename for entry in reversed(source[-steps:]))]

    def rebase(self) -> None:
        """The next edits start from the file as it is now."""
        self.base_filename = self.current_filename
        self.state = EditState()

    def restore(self, filename: str, base_filename: str, state: EditState, summary: str) -> str:
        """Show a file from the persistent history (its chain is read again afterwards); the status text."""
        self._show(filename, base_filename, state, summary)
        self.persistent = []
        return _STATUS["undo"].format(self.summary)

    @property
    def generation(self) -> int:
        """Changes whenever an edit starts or the history moves: work started before is stale."""
        return self._generation

    def _show(self, filename: str, base_filename: str, state: EditState, summary: str) -> None:
        self.current_filename = filename
        self.base_filename = base_filename
        self.state = state
        self.summary = summary or (ORIGINAL_AUDIO if filename == base_filename else filename)
        self._generation += 1  # a result still on its way is stale now

    def menus(self) -> tuple[list[str], list[str]]:
        """Undo and redo menu labels, newest first, at most `history_size` each."""
        limit = self.history_size
        undo = [entry.summary.strip() or _EMPTY_LABEL["undo"] for entry in reversed(self.undo[-limit:])]
        redo = [entry.summary.strip() or _EMPTY_LABEL["redo"] for entry in reversed(self.redo[-limit:])]
        return (undo or self.persistent[:limit], redo)

    def _entry(self) -> HistoryEntry:
        return HistoryEntry(self.base_filename, self.current_filename, self.state, self.summary)

    def _push(self, stack: list[HistoryEntry], entry: HistoryEntry) -> None:
        stack.append(entry)
        del stack[: max(0, len(stack) - self.history_size)]


def follow_files(
    sessions: list[FieldSession], names: list[str], make: Callable[[int, str], FieldSession]
) -> list[FieldSession]:
    """The sessions of a field's files ``names``, in field order (SPEC C8).

    A file still in the field keeps its session, and so its history, wherever it moved; a new file gets one from
    ``make(index, name)``. A file no longer in the field loses its session, and any edit it runs is stale.
    """
    free = list(sessions)
    followed: list[FieldSession] = []
    for index, name in enumerate(names):
        fs = next((each for each in free if each.current_filename == name), None)
        if fs is None:
            fs = make(index, name)
        else:
            free.remove(fs)
        fs.index = index
        followed.append(fs)
    for gone in free:
        gone.cancel()
    return followed
