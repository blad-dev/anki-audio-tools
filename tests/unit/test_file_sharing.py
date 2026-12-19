"""Share uploads to Catbox and Litterbox (F-TB-09): the original's tests/test_file_sharing.py."""

from __future__ import annotations

import io
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from typing import Any, cast

import pytest
from snappy_audio_editor.file_sharing import (
    CATBOX_UPLOAD_URL,
    LITTERBOX_RETENTION,
    LITTERBOX_UPLOAD_URL,
    FileSharingError,
    _multipart_body,
    upload_file,
)


class _Response:
    def __init__(self, text: str) -> None:
        self._text = text

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def read(self) -> bytes:
        return self._text.encode("utf-8")


def test_upload_file_posts_to_catbox_without_retention(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")
    captured: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, *, timeout: float) -> _Response:
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["content_type"] = request.get_header("Content-type")
        captured["user_agent"] = request.get_header("User-agent")
        captured["body"] = request.data
        return _Response("https://files.catbox.moe/share123.mp3")

    monkeypatch.setattr("snappy_audio_editor.file_sharing.urllib.request.urlopen", fake_urlopen)

    result = upload_file(source, "catbox")

    assert result == "https://files.catbox.moe/share123.mp3"
    assert captured["url"] == CATBOX_UPLOAD_URL
    assert captured["timeout"] == 60.0
    assert b'name="reqtype"' in captured["body"]
    assert b"fileupload" in captured["body"]
    assert b'name="fileToUpload"; filename="clip.mp3"' in captured["body"]
    assert b'name="time"' not in captured["body"]
    assert captured["user_agent"] == "snappy-audio-editor/1"


def test_upload_file_posts_utf_media_filename_as_utf8(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "Даии_青山_voice.opus"
    source.write_bytes(b"audio")
    captured: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, *, timeout: float) -> _Response:
        del timeout
        captured["body"] = request.data
        return _Response("https://files.catbox.moe/share123.opus")

    monkeypatch.setattr("snappy_audio_editor.file_sharing.urllib.request.urlopen", fake_urlopen)

    result = upload_file(source, "catbox")

    assert result == "https://files.catbox.moe/share123.opus"
    assert 'name="fileToUpload"; filename="Даии_青山_voice.opus"'.encode() in captured["body"]
    assert b"audio" in captured["body"]


def test_upload_file_escapes_problematic_filename_header_characters() -> None:
    class ProblematicPath:
        name = 'quote"line\nback\\slash.opus'

        def read_bytes(self) -> bytes:
            return b"audio"

    _content_type, body = _multipart_body([("reqtype", "fileupload")], cast("Path", ProblematicPath()))
    upload_header = body.split(b"Content-Type:", 1)[0]
    assert b'filename="quote\\"line back\\\\slash.opus"' in upload_header
    assert b"filename*=UTF-8''quote%22line%0Aback%5Cslash.opus" in upload_header


def test_upload_file_posts_to_litterbox_with_fixed_72h_retention(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")
    captured: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, *, timeout: float) -> _Response:
        del timeout
        captured["url"] = request.full_url
        captured["body"] = request.data
        return _Response("https://litterbox.catbox.moe/abc123/clip.mp3")

    monkeypatch.setattr("snappy_audio_editor.file_sharing.urllib.request.urlopen", fake_urlopen)

    result = upload_file(source, "litterbox")

    assert result == "https://litterbox.catbox.moe/abc123/clip.mp3"
    assert captured["url"] == LITTERBOX_UPLOAD_URL
    assert LITTERBOX_RETENTION == "72h"
    assert b'name="time"' in captured["body"]
    assert b"72h" in captured["body"]


def test_upload_file_rejects_non_url_response(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")

    monkeypatch.setattr(
        "snappy_audio_editor.file_sharing.urllib.request.urlopen",
        lambda request, *, timeout: _Response("nope"),
    )

    with pytest.raises(FileSharingError, match="Unexpected upload response: nope"):
        upload_file(source, "catbox")


def test_upload_file_maps_timeout_to_file_sharing_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")

    def fake_urlopen(request: urllib.request.Request, *, timeout: float) -> _Response:
        del request, timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr("snappy_audio_editor.file_sharing.urllib.request.urlopen", fake_urlopen)

    with pytest.raises(FileSharingError, match="Upload timed out"):
        upload_file(source, "catbox")


def test_upload_file_maps_http_errors_to_file_sharing_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")

    def fake_urlopen(request: urllib.request.Request, *, timeout: float) -> _Response:
        del timeout
        raise urllib.error.HTTPError(
            request.full_url,
            503,
            "service unavailable",
            hdrs=Message(),
            fp=io.BytesIO(b"slow down"),
        )

    monkeypatch.setattr("snappy_audio_editor.file_sharing.urllib.request.urlopen", fake_urlopen)

    with pytest.raises(FileSharingError, match="Upload failed with HTTP 503: slow down"):
        upload_file(source, "catbox")


def test_upload_file_rejects_unknown_target_before_network(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp3"
    source.write_bytes(b"audio")

    with pytest.raises(FileSharingError, match="Unsupported share target: somewhere"):
        upload_file(source, "somewhere")
