"""Anki removes a hook that raises, so none of the add-on's may (SPEC §5.2)."""

from __future__ import annotations

import logging

import pytest
import snappy_audio_editor


def test_a_failing_hook_is_logged_and_gives_anki_the_fallback(caplog: pytest.LogCaptureFixture) -> None:
    def broken(js: str, _note: object) -> str:
        raise ValueError("boom")

    guarded = snappy_audio_editor._guarded(broken, lambda js, *_: js)
    with caplog.at_level(logging.ERROR):
        assert guarded("js", None) == "js"
    assert "broken failed" in caplog.text
    assert "boom" in caplog.text


def test_a_working_hook_is_untouched() -> None:
    guarded = snappy_audio_editor._guarded(lambda js, note: js + note, lambda js, *_: js)
    assert guarded("a", "b") == "ab"
