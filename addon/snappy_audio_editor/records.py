"""A cheap value class. A dataclass costs about 0.3 ms to create at import (P7); this costs nothing."""

from __future__ import annotations

from typing import Any


class Record:
    """Equality, hash and repr over ``__slots__``; subclasses write their own ``__init__``."""

    __slots__ = ()

    def _values(self) -> tuple[Any, ...]:
        return tuple(getattr(self, name) for name in self.__slots__)

    def __eq__(self, other: object) -> bool:
        return type(other) is type(self) and self._values() == other._values()  # type: ignore[attr-defined]

    def __hash__(self) -> int:
        return hash(self._values())

    def __repr__(self) -> str:
        args = ", ".join(f"{name}={getattr(self, name)!r}" for name in self.__slots__)
        return f"{type(self).__name__}({args})"
