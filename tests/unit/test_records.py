"""The value class the pure modules share."""

from __future__ import annotations

from snappy_audio_editor.operations import EditConfig, EditState


def test_records_with_the_same_values_are_equal_and_say_what_they_hold() -> None:
    assert EditState(1.5) == EditState(1.5) != EditState(2.0)
    assert EditConfig() != EditState()
    assert len({EditState(1.5), EditState(1.5), EditState(2.0)}) == 2
    assert hash(EditState(1.5)) != hash(EditState(2.0))
    assert repr(EditState(1.5, -3.0)) == "EditState(pauses=None, speed=1.5, volume_db=-3.0)"
