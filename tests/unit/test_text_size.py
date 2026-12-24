"""The size setting (SPEC C21): what it accepts, and how large a window gets."""

from __future__ import annotations

import pytest
from snappy_audio_editor.text_size import fitted, size_percent


@pytest.mark.parametrize("value", [80, 113, 150, 200])
def test_every_size_in_the_range_counts(value: int) -> None:
    assert size_percent({"interface_size_percent": value}) == value


@pytest.mark.parametrize("value", [None, 79, 201, "150", 0])
def test_any_other_size_is_the_usual_one(value: object) -> None:
    assert size_percent({"interface_size_percent": value}) == 100


def test_a_window_grows_with_its_page_as_far_as_the_screen_has_room() -> None:
    assert fitted((700, 500), 100, (1000, 800)) == (700, 500)
    assert fitted((700, 500), 125, (1000, 800)) == (875, 625)
    assert fitted((701, 501), 125, (1000, 800)) == (876, 626)  # Qt takes whole pixels only
    assert fitted((700, 500), 200, (1000, 800)) == (1000, 800)
    assert fitted((700, 500), 200, (640, 480)) == (700, 500)  # never smaller than usual
