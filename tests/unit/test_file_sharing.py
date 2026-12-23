"""Share uploads to Catbox and Litterbox (F-TB-09): the original's tests/test_file_sharing.py, with a local web server
instead of a fake urlopen, and the ways an upload fails (suite #11, SPEC §8.4)."""

from __future__ import annotations

import inspect
import socket
import ssl
import threading
import urllib.error
from collections.abc import Callable, Iterator
from email.parser import BytesParser
from pathlib import Path
from typing import cast

import pytest
from snappy_audio_editor import file_sharing
from snappy_audio_editor.errors import why_no_connection
from snappy_audio_editor.file_sharing import (
    CATBOX_UPLOAD_URL,
    LITTERBOX_RETENTION,
    LITTERBOX_UPLOAD_URL,
    FileSharingError,
    _multipart_body,
    upload_file,
)

from tests.fake_server import (
    CAN_TRUST,
    CERTIFICATE,
    PORTAL,
    Answer,
    Asked,
    FakeServer,
    no_such_name,
    redirect,
    refused_port,
    reply,
    silent,
    slow,
    use_proxy,
)

LINK = "https://files.catbox.moe/share123.mp3"
AUDIO = bytes(range(256)) * 300
Serve = Callable[..., FakeServer]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "clip.mp3"
    path.write_bytes(AUDIO)
    return path


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Serve]:
    """Start a server that stands for both hosts."""
    use_proxy(monkeypatch, None)
    servers: list[FakeServer] = []

    def start(*script: Answer, tls: bool = False, hosts: bool = True) -> FakeServer:
        servers.append(FakeServer(*script, tls=tls))
        if hosts:
            to(monkeypatch, servers[-1].url)
        return servers[-1]

    yield start
    for server in servers:
        server.close()


def to(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setattr(file_sharing, "CATBOX_UPLOAD_URL", f"{url}/user/api.php")
    monkeypatch.setattr(file_sharing, "LITTERBOX_UPLOAD_URL", f"{url}/resources/internals/api.php")


def form(asked: Asked) -> dict[str, tuple[str | None, bytes]]:
    """The fields of an upload as a web server reads them: (file name, contents)."""
    head = f"Content-Type: {asked.headers['Content-Type']}\r\n\r\n".encode()
    parts = cast("list", BytesParser().parsebytes(head + asked.body).get_payload())
    return {
        part.get_param("name", header="content-disposition"): (part.get_filename(), part.get_payload(decode=True))
        for part in parts
    }


def test_the_hosts_and_the_time_limit() -> None:
    assert CATBOX_UPLOAD_URL == "https://catbox.moe/user/api.php"
    assert LITTERBOX_UPLOAD_URL == "https://litterbox.catbox.moe/resources/internals/api.php"
    assert LITTERBOX_RETENTION == "72h"
    assert inspect.signature(upload_file).parameters["timeout_s"].default == 60.0


def test_upload_file_posts_to_catbox_without_retention(serve: Serve, source: Path) -> None:
    server = serve(reply(LINK.encode()))
    assert upload_file(source, "catbox") == LINK
    (asked,) = server.asked
    assert (asked.method, asked.path) == ("POST", "/user/api.php")
    assert asked.headers["User-Agent"] == "snappy-audio-editor/1"
    assert form(asked) == {"reqtype": (None, b"fileupload"), "fileToUpload": ("clip.mp3", AUDIO)}


def test_upload_file_posts_to_litterbox_with_fixed_72h_retention(serve: Serve, source: Path) -> None:
    server = serve(reply(b"https://litterbox.catbox.moe/abc123/clip.mp3\n"))
    assert upload_file(source, "litterbox") == "https://litterbox.catbox.moe/abc123/clip.mp3"
    (asked,) = server.asked
    assert asked.path == "/resources/internals/api.php"
    assert form(asked) == {
        "reqtype": (None, b"fileupload"),
        "time": (None, b"72h"),
        "fileToUpload": ("clip.mp3", AUDIO),
    }


def test_upload_file_escapes_problematic_filename_header_characters() -> None:
    class ProblematicPath:
        name = 'quote"line\nback\\slash.opus'

        def read_bytes(self) -> bytes:
            return b"audio"

    _content_type, body = _multipart_body([("reqtype", "fileupload")], cast("Path", ProblematicPath()))
    upload_header = body.split(b"Content-Type:", 1)[0]
    assert b'filename="quote\\"line back\\\\slash.opus"' in upload_header
    assert b"filename*=UTF-8''quote%22line%0Aback%5Cslash.opus" in upload_header


def test_upload_file_rejects_unknown_target_before_network(serve: Serve, source: Path) -> None:
    server = serve(reply(LINK.encode()))
    with pytest.raises(FileSharingError, match="Unsupported share target: somewhere"):
        upload_file(source, "somewhere")
    with pytest.raises(FileSharingError, match="Missing upload file"):
        upload_file(source.with_name("gone.mp3"), "catbox")
    assert server.asked == []


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (reply(b"nope"), "Unexpected upload response: nope"),
        (reply(b""), "Unexpected upload response: "),
        (reply(b'{"url": "https://x.example/a.mp3"}'), "Unexpected upload response: {"),
        (reply(PORTAL, Content_Type="text/html"), "Unexpected upload response: <!DOCTYPE html>"),
        (reply(b"slow down", 503), "Upload failed with HTTP 503: slow down"),
        (reply(b"", 500), "Upload failed with HTTP 500: Internal Server Error"),
        (reply(PORTAL, 502, Content_Type="text/html"), "Upload failed with HTTP 502: "),
        (reply(b"File too big", 413), "Upload failed with HTTP 413: File too big"),
        (reply(b"half an exp", 500, length=90), "Upload failed with HTTP 500: Internal Server Error"),
        (reply(LINK.encode(), sent=20), "Upload failed: "),
        (reply(LINK.encode(), length=900), "Upload failed: "),
        (redirect("/user/api.php"), "Upload failed with HTTP 302: "),
        (redirect("/elsewhere", 307), "Upload failed with HTTP 307: "),
        (lambda handler: None, "Upload failed: Remote end closed connection without response"),
        (lambda handler: handler.wfile.write(b"not http at all\r\n\r\n"), "Upload failed: "),
    ],
    ids=[
        *("text", "nothing", "json", "portal", "503", "500", "502 with html", "413", "500 cut off", "link cut off"),
        *("wrong length", "redirect loop", "redirect 307", "no answer", "not http"),
    ],
)
def test_a_failed_upload_says_why_and_the_next_one_works(serve: Serve, source: Path, answer: Answer, why: str) -> None:
    server = serve(answer)
    with pytest.raises(FileSharingError) as caught:
        upload_file(source, "catbox", timeout_s=5.0)
    assert str(caught.value).startswith(why)
    server.script[:] = [reply(LINK.encode())]
    assert upload_file(source, "catbox", timeout_s=5.0) == LINK
    assert [path.name for path in source.parent.iterdir()] == ["clip.mp3"] and source.read_bytes() == AUDIO


def test_a_link_without_a_content_length_is_taken(serve: Serve, source: Path) -> None:
    serve(reply(LINK.encode(), length=None))
    assert upload_file(source, "catbox") == LINK


def test_an_upload_that_is_sent_on_ends_at_what_the_other_address_says(serve: Serve, source: Path) -> None:
    other = serve(reply(PORTAL), hosts=False)
    serve(redirect(f"{other.url}/login"))
    with pytest.raises(FileSharingError, match="Unexpected upload response: <!DOCTYPE"):
        upload_file(source, "catbox")
    assert [(asked.method, asked.body) for asked in other.asked] == [("GET", b"")]  # the user's audio does not go there


def test_no_answer_ends_at_the_time_limit(serve: Serve, source: Path) -> None:
    serve(silent)
    with pytest.raises(FileSharingError, match=r"^Upload timed out$"):
        upload_file(source, "catbox", timeout_s=0.1)


def test_a_server_that_takes_no_data_ends_at_the_time_limit(serve: Serve, source: Path, monkeypatch) -> None:
    """It accepts the connection and reads nothing: the limit passes while the file is sent."""
    serve()
    with socket.socket() as deaf:
        deaf.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        deaf.bind(("127.0.0.1", 0))
        deaf.listen()
        to(monkeypatch, f"http://127.0.0.1:{deaf.getsockname()[1]}")
        source.write_bytes(bytes(30_000_000))
        with pytest.raises(FileSharingError, match=r"^Upload timed out$"):
            upload_file(source, "catbox", timeout_s=0.1)


def test_a_slow_answer_is_waited_for_while_it_comes(serve: Serve, source: Path) -> None:
    serve(slow(LINK.encode(), 4, 0.1))
    assert upload_file(source, "catbox", timeout_s=0.8) == LINK  # ~1 s in all


def test_no_connection(serve: Serve, source: Path, monkeypatch) -> None:
    serve()
    to(monkeypatch, f"http://127.0.0.1:{refused_port()}")
    with pytest.raises(FileSharingError, match=r"^Upload failed: \[(Errno|WinError) \d+\] "):
        upload_file(source, "catbox", timeout_s=10.0)
    no_such_name(monkeypatch)
    to(monkeypatch, "http://share.invalid")
    with pytest.raises(FileSharingError, match=r"^Upload failed: .*Name or service not known"):
        upload_file(source, "catbox")


def test_a_certificate_nobody_vouches_for_is_refused(serve: Serve, source: Path, monkeypatch) -> None:
    server = serve(reply(LINK.encode()), tls=True)
    with pytest.raises(FileSharingError, match=r"^Upload failed: [^(].*(CERTIFICATE_VERIFY_FAILED|certificate)"):
        upload_file(source, "catbox")
    assert server.asked == []
    if CAN_TRUST:
        monkeypatch.setenv("SSL_CERT_FILE", str(CERTIFICATE))
        assert upload_file(source, "catbox") == LINK


def test_a_plain_proxy(serve: Serve, source: Path, monkeypatch) -> None:
    proxy = serve(reply(LINK.encode()))
    to(monkeypatch, "http://share.invalid")
    use_proxy(monkeypatch, proxy.url)
    assert upload_file(source, "catbox") == LINK
    assert proxy.asked[0].path == "http://share.invalid/user/api.php"
    assert form(proxy.asked[0])["fileToUpload"] == ("clip.mp3", AUDIO)


@pytest.mark.skipif(not CAN_TRUST, reason="the system does not trust the test's certificate")
def test_a_proxy_for_https(serve: Serve, source: Path, monkeypatch) -> None:
    host = serve(reply(LINK.encode()), tls=True)
    proxy = serve(reply(b"", 403), hosts=False)
    proxy.tunnel = host.port
    to(monkeypatch, "https://share.invalid")
    use_proxy(monkeypatch, proxy.url.replace("http://", "http://me:secret@"))
    monkeypatch.setenv("SSL_CERT_FILE", str(CERTIFICATE))
    assert upload_file(source, "catbox") == LINK
    assert [(asked.method, asked.path) for asked in proxy.asked] == [("CONNECT", "share.invalid:443")]
    assert proxy.asked[0].headers["Proxy-Authorization"] == "Basic bWU6c2VjcmV0"
    assert "Proxy-Authorization" not in host.asked[0].headers


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("status", [403, 407], ids=["refuses", "wants a password"])
def test_a_proxy_that_does_not_let_through(serve: Serve, source: Path, monkeypatch, scheme: str, status: int) -> None:
    proxy = serve(reply(b"ask the administrator", status, Proxy_Authenticate="Basic realm=x"))
    to(monkeypatch, f"{scheme}://share.invalid")
    use_proxy(monkeypatch, proxy.url)
    with pytest.raises(FileSharingError, match=rf"^Upload failed.* {status}"):
        upload_file(source, "catbox")

    # the user changes the proxy in the system's settings: it counts at once, without a restart
    to(monkeypatch, "http://share.invalid")
    use_proxy(monkeypatch, serve(reply(LINK.encode()), hosts=False).url)
    assert upload_file(source, "catbox") == LINK


def test_a_proxy_that_is_not_there(serve: Serve, source: Path, monkeypatch) -> None:
    serve()
    to(monkeypatch, "https://share.invalid")
    use_proxy(monkeypatch, f"http://127.0.0.1:{refused_port()}")
    with pytest.raises(FileSharingError, match=r"^Upload failed: \[(Errno|WinError) "):
        upload_file(source, "catbox", timeout_s=10.0)


def test_uploads_at_the_same_time_do_not_mix(serve: Serve, source: Path) -> None:
    def link(handler) -> None:
        name = form(handler.asked)["fileToUpload"][0]
        reply(f"https://files.catbox.moe/{name}".encode())(handler)

    serve(link)
    links: dict[str, str] = {}
    paths = [source.with_name(f"{number}.mp3") for number in range(8)]
    for path in paths:
        path.write_bytes(path.name.encode() * 5000)
    threads = [
        threading.Thread(target=lambda path=path: links.update({path.name: upload_file(path, "catbox")}))
        for path in paths
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert links == {path.name: f"https://files.catbox.moe/{path.name}" for path in paths}


def test_a_certificate_refused_by_windows_or_macos_is_told_in_plain_words() -> None:
    refused = ssl.SSLCertVerificationError("The certificate is not trusted.")
    assert why_no_connection(urllib.error.URLError(refused)) == "The certificate is not trusted."
