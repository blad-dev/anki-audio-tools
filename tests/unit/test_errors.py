"""Error codes and their help pages (F-ERR)."""

from __future__ import annotations

import ssl
from urllib.error import URLError

from snappy_audio_editor.errors import coded, why_no_connection


def test_a_message_gets_its_code_and_help_page_once() -> None:
    message = coded("AQE-AUDIO-001", "Broken.")
    page = "https://ganqqwerty.github.io/anki-audio-tools/errors/AQE-AUDIO-001/"
    assert message == f"AQE-AUDIO-001: Broken. Help: {page}"
    assert coded("AQE-BATCH-001", message) == message


def test_a_certificate_refused_by_windows_or_macos_is_told_in_plain_words() -> None:
    assert why_no_connection(URLError(ssl.SSLCertVerificationError("Not trusted."))) == "Not trusted."
    openssl, gone = ssl.SSLError(1, "bad record"), OSError("no route")  # these say it well themselves
    assert why_no_connection(URLError(openssl)) is openssl
    assert why_no_connection(URLError(gone)) is gone
