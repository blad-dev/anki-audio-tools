"""The pitch line shows the movements learners look for: accents and tones (F-GRA-12).

Ported from the original's e2e/test_editor_language_contours.py. The original read the line from its SVG paths; v2
draws on a Canvas, so the page's test API reports the points it drew.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from statistics import median
from typing import Any

import pytest

from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.language_contours import write_contour
from tests.e2e.playback_helpers import configure

CLEARLY = 16  # px, of the plot's height


@contextmanager
def _drawn(anki_mw, name: str, **config: Any):
    """The drawn graph of the contour, and the median height (y, downwards) of its line in a named window."""
    source = Path(anki_mw.col.media.dir()) / f"editor_{name}.wav"
    contour = write_contour(source, name)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, **config)
    editor, parent = open_editor(anki_mw, note)
    try:
        state = click_graph_and_wait(
            editor, lambda value: value["sourceFilename"] == source.name and value["pitchPaths"] > 0
        )

        def y(window: str) -> float:
            start, end = contour.windows[window]
            return median(y for ms, y in state["pitchLine"] if start <= ms <= end)

        yield state, y
    finally:
        editor.set_note(None)
        parent.close()


def test_visualizer_shows_japanese_nakadaka_internal_pitch_drop(anki_mw) -> None:
    with _drawn(anki_mw, "ja_nakadaka") as (_state, y):
        assert y("post_drop_low") - y("pre_drop_high") >= CLEARLY


def test_visualizer_shows_japanese_odaka_drop_on_particle(anki_mw) -> None:
    with _drawn(anki_mw, "ja_odaka_particle") as (_state, y):
        assert y("particle_low") - y("word_high") >= CLEARLY


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [
        ("zh_tone2", "early", "late"),
        ("zh_tone4", "late", "early"),
        ("vi_sac", "early", "late"),
        ("vi_huyen", "late", "early"),
        ("vi_nang", "late_low", "early"),
    ],
)
def test_visualizer_shows_language_specific_rising_and_falling_tones(anki_mw, name: str, low: str, high: str) -> None:
    with _drawn(anki_mw, name) as (_state, y):
        assert y(low) - y(high) >= CLEARLY


def _dips(y) -> None:
    assert y("trough") - y("early") >= CLEARLY
    assert y("trough") - y("late") >= CLEARLY


def test_visualizer_shows_mandarin_tone3_dip(anki_mw) -> None:
    with _drawn(anki_mw, "zh_tone3") as (_state, y):
        _dips(y)


def test_visualizer_shows_vietnamese_hoi_dip(anki_mw) -> None:
    with _drawn(anki_mw, "vi_hoi") as (_state, y):
        _dips(y)


def test_visualizer_shows_vietnamese_nga_broken_rise(anki_mw) -> None:
    with _drawn(anki_mw, "vi_nga", graph_connect_short_dropouts_ms=0, graph_smoothness="raw") as (state, y):
        assert state["pitchPaths"] >= 2
        assert y("pre_break") - y("late") >= CLEARLY
