"""Error codes and their help pages (F-ERR)."""

from __future__ import annotations

from snappy_audio_editor.errors import coded


def test_a_message_gets_its_code_and_help_page_once() -> None:
    message = coded("AQE-AUDIO-001", "Broken.")
    page = "https://ganqqwerty.github.io/anki-audio-tools/errors/AQE-AUDIO-001/"
    assert message == f"AQE-AUDIO-001: Broken. Help: {page}"
    assert coded("AQE-BATCH-001", message) == message
