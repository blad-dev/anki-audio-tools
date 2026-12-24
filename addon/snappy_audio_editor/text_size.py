"""The size of the toolbar, its menus and the add-on's windows (SPEC C21), beside Anki's own "User interface size"."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

KEY = "interface_size_percent"
SMALLEST, LARGEST = 80, 200


def size_percent(config: Mapping[str, Any]) -> int:
    value = config.get(KEY)
    return value if isinstance(value, int) and SMALLEST <= value <= LARGEST else 100


def fitted(size: tuple[int, int], percent: int, room: tuple[int, int]) -> tuple[int, int]:
    """A window's ``size`` with its page enlarged by ``percent``: larger too, as far as the screen has ``room``."""
    (width, height), (most_wide, most_high) = size, room
    return (
        max(width, min(width * percent // 100, most_wide)),
        max(height, min(height * percent // 100, most_high)),
    )
