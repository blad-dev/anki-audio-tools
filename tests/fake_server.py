"""A web server on 127.0.0.1 that fails in the ways real ones do (suite #11, SPEC §8.4). It also stands for a proxy:
a plain one answers for the address it is asked for, a CONNECT leads to ``tunnel``."""

from __future__ import annotations

import http.server
import os
import re
import select
import socket
import ssl
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest

# Its own authority, for 127.0.0.1, localhost, engine.invalid and share.invalid. Nothing else trusts it.
CERTIFICATE = Path(__file__).with_name("fake_server.pem")
# Windows and macOS judge certificates themselves (Anki's truststore), and a test cannot add one to their store.
CAN_TRUST = sys.platform == "linux"
PORTAL = b"<!DOCTYPE html><html><head><title>Hotel Wi-Fi</title></head><body>Please sign in</body></html>"


class Asked(NamedTuple):
    method: str
    path: str
    headers: Any
    body: bytes


Answer = Callable[["Handler"], None]


class Handler(http.server.BaseHTTPRequestHandler):
    fake: FakeServer
    asked: Asked

    def answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.asked = Asked(self.command, self.path, self.headers, body)
        self.fake.asked.append(self.asked)
        script = self.fake.script
        (script.pop(0) if len(script) > 1 else script[0])(self)

    do_GET = do_POST = answer  # noqa: N815 - http.server's names

    def do_CONNECT(self) -> None:
        if self.fake.tunnel is None:
            return self.answer()
        self.fake.asked.append(Asked(self.command, self.path, self.headers, b""))
        with socket.create_connection(("127.0.0.1", self.fake.tunnel)) as there:
            self.send_response(200)
            self.end_headers()
            ends = {self.connection: there, there: self.connection}
            while not self.fake.closed.is_set():
                for end in select.select(list(ends), [], [], 0.1)[0]:
                    if not (data := end.recv(1 << 16)):
                        return None
                    ends[end].sendall(data)

    def log_message(self, format: str, *args: object) -> None:
        pass


class _Http(http.server.ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        pass  # the client went away, as it should


class FakeServer:
    """Each request gets the next answer of ``script``; the last one stays. ``asked``: the requests so far."""

    def __init__(self, *script: Answer, tls: bool = False) -> None:
        self.script, self.asked, self.closed = list(script), list[Asked](), threading.Event()
        self.tunnel: int | None = None
        self.http = _Http(("127.0.0.1", 0), type("OwnHandler", (Handler,), {"fake": self}))
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(CERTIFICATE)
            self.http.socket = context.wrap_socket(self.http.socket, server_side=True)
        self.port = self.http.server_port
        self.url = f"{'https' if tls else 'http'}://127.0.0.1:{self.port}"
        threading.Thread(target=lambda: self.http.serve_forever(0.02), daemon=True).start()

    def ranges(self) -> list[str | None]:
        return [asked.headers.get("Range") for asked in self.asked]

    def close(self) -> None:
        self.closed.set()
        self.http.shutdown()
        self.http.server_close()


def reply(
    body: bytes = b"", status: int = 200, *, length: int | None = -1, sent: int | None = None, **headers: str
) -> Answer:
    """``length``: what Content-Length claims (None: it is missing); ``sent``: the connection ends after so many."""

    def answer(handler: Handler) -> None:
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name.replace("_", "-"), value)
        if length is not None:
            handler.send_header("Content-Length", str(len(body) if length < 0 else length))
        handler.end_headers()
        handler.wfile.write(body[:sent])

    return answer


def redirect(to: str, status: int = 302) -> Answer:
    return reply(b"moved", status, Location=to)


def silent(handler: Handler) -> None:
    """The request arrives, and nothing comes back."""
    handler.fake.closed.wait(30)


def slow(body: bytes, piece: int, pause: float) -> Answer:
    def answer(handler: Handler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        for start in range(0, len(body), piece):
            handler.wfile.write(body[start : start + piece])
            if handler.fake.closed.wait(pause):
                return

    return answer


def file(data: bytes, *, cut: int | None = None, stall: bool = False, ranges: bool = True) -> Answer:
    """``data`` as a file server sends it, with Range; after ``cut`` bytes the connection ends, or goes silent."""

    def answer(handler: Handler) -> None:
        wanted, start = re.fullmatch(r"bytes=(\d+)-", handler.headers.get("Range") or ""), 0
        if wanted and ranges:
            start = int(wanted[1])
            if start >= len(data):
                handler.send_error(416)
                return
            handler.send_response(206)
            handler.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            handler.send_response(200)
        handler.send_header("Content-Length", str(len(data) - start))
        handler.end_headers()
        handler.wfile.write(data[start:] if cut is None else data[start : start + cut])
        if stall:
            silent(handler)

    return answer


def refused_port() -> int:
    """A port nobody listens on."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return taken.getsockname()[1]


def use_proxy(monkeypatch: pytest.MonkeyPatch, url: str | None) -> None:
    """``url`` is the proxy of this computer; None: it has none, whatever the system says."""
    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    if url is None:
        monkeypatch.setenv("no_proxy", "*")
    else:
        monkeypatch.setenv("http_proxy", url)
        monkeypatch.setenv("https_proxy", url)


def no_such_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """No name is found: what a computer without a connection sees. (No test asks a real name server.)"""

    def look(host: str, *_: object, **__: object) -> None:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", look)


def until(condition: Callable[[], object], seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)
