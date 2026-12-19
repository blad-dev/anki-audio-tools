"""Per-field edit state, base file and stale checks; pure (SPEC §5.2, F-FLD-04, F-OPS-22)."""

from __future__ import annotations

from .operations import EditState


class FieldSession:
    """One audio file of a field: several files in a field each get one (SPEC C8)."""

    __slots__ = ("_generation", "_pending", "base_filename", "current_filename", "index", "note_id", "ord", "state")

    def __init__(self, note_id: int, ord: int, base_filename: str, index: int = 0) -> None:
        self.note_id = note_id
        self.ord = ord
        self.index = index
        self.base_filename = base_filename
        self.current_filename = base_filename
        self.state = EditState()
        self._generation = 0
        self._pending: dict[int, EditState] = {}

    @property
    def key(self) -> str:
        """The engine's field key: a newer job for the same key cancels the older one."""
        return f"{self.note_id}:{self.ord}:{self.index}"

    def begin_edit(self, new_state: EditState) -> int:
        self._generation += 1
        self._pending = {self._generation: new_state}
        return self._generation

    def is_current(self, generation: int) -> bool:
        return generation == self._generation and generation in self._pending

    def finish(self, generation: int, filename: str) -> None:
        self.state = self._pending.pop(generation)
        self.current_filename = filename

    def abandon(self, generation: int) -> None:
        self._pending.pop(generation, None)
