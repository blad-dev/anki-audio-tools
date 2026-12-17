"""Per-field edit state, base file and stale checks; pure (SPEC §5.2, F-FLD-04, F-OPS-22)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .operations import EditState


@dataclass
class FieldSession:
    note_id: int
    ord: int
    base_filename: str
    current_filename: str = ""
    state: EditState = field(default_factory=EditState)
    _generation: int = 0
    _pending: dict[int, EditState] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.current_filename = self.current_filename or self.base_filename

    @property
    def key(self) -> str:
        """The engine's field key: a newer job for the same key cancels the older one."""
        return f"{self.note_id}:{self.ord}"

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
