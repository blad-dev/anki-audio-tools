"""The engine pack: download, check, unpack (F-RUN-01, SPEC §7). A small local server stands for GitHub."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import random
import shutil
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from snappy_audio_editor import engine_install
from snappy_audio_editor.engine_install import InstallError, Pack, install, intact, load_pack, remove_others

from tests.fake_server import (
    CAN_TRUST,
    CERTIFICATE,
    PORTAL,
    Answer,
    FakeServer,
    Handler,
    file,
    no_such_name,
    redirect,
    refused_port,
    reply,
    silent,
    slow,
    use_proxy,
)

BINARY = random.Random(1).randbytes(600_000)


def make_zip(path: Path, files: dict[str, bytes], manifest: dict | None = None) -> bytes:
    sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, data in files.items():
            pack.writestr(name, data)
        pack.writestr("manifest.json", json.dumps(manifest or {"version": "1", "target": "x", "files": sums}))
    return path.read_bytes()


class Server(FakeServer):
    """Serves ``data`` with Range; ``cut`` ends the first answers after that many bytes, ``status`` refuses them.
    A test that needs another answer puts it into ``script``."""

    def __init__(self, data: bytes) -> None:
        super().__init__(self._serve)
        self.data, self.cut, self.status, self.with_ranges = data, list[int](), list[int](), True
        self.pack_url = f"{self.url}/pack.zip"

    def _serve(self, handler: Handler) -> None:
        if self.status:
            return handler.send_error(self.status.pop(0))
        return file(self.data, cut=self.cut.pop(0) if self.cut else None, ranges=self.with_ranges)(handler)


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    use_proxy(monkeypatch, None)
    served = Server(make_zip(tmp_path / "made.zip", {"snappy-engine": BINARY, "LICENSES/ffmpeg.txt": b"LGPL"}))
    yield served
    served.close()


@pytest.fixture
def pack(server: Server) -> Pack:
    return Pack(server.pack_url, len(server.data), hashlib.sha256(server.data).hexdigest())


def test_a_pack_is_downloaded_checked_and_put_in_place(server, pack, tmp_path) -> None:
    folder, told = tmp_path / "engine" / "1-x", []
    install(pack, folder, told.append)
    assert (folder / "snappy-engine").read_bytes() == BINARY
    assert (folder / "LICENSES" / "ffmpeg.txt").read_bytes() == b"LGPL"
    if os.name == "posix":
        assert os.access(folder / "snappy-engine", os.X_OK)
    assert intact(folder)
    assert told[0] == 0 and told[-1] == 100 and told == sorted(set(told))
    assert [path.name for path in folder.parent.iterdir()] == ["1-x"]  # no download and no temporary folder left


def test_a_broken_download_goes_on_where_it_stopped(server, pack, tmp_path) -> None:
    server.cut = [5000, 100]
    install(pack, tmp_path / "e" / "1-x", lambda percent: None, pauses=(0.0, 0.0))
    assert server.ranges() == [None, "bytes=5000-", "bytes=5100-"]


def test_a_download_of_an_earlier_session_goes_on(server, pack, tmp_path) -> None:
    folder = tmp_path / "e" / "1-x"
    folder.parent.mkdir()
    engine_install.part_file(folder).write_bytes(server.data[:1000])
    install(pack, folder, lambda percent: None)
    assert server.ranges() == ["bytes=1000-"] and intact(folder)


def test_a_server_without_ranges_sends_it_all_again(server, pack, tmp_path) -> None:
    server.with_ranges, server.cut = False, [1000]
    install(pack, tmp_path / "e" / "1-x", lambda percent: None, pauses=(0.0,))
    assert len(server.asked) == 2 and intact(tmp_path / "e" / "1-x")


def test_a_wrong_download_is_not_installed_and_not_kept(server, pack, tmp_path) -> None:
    server.data = server.data[:-1] + b"\x00" + b"more"
    folder = tmp_path / "e" / "1-x"
    with pytest.raises(InstallError, match="damaged"):
        install(pack, folder, lambda percent: None)
    assert list(folder.parent.iterdir()) == []


def test_it_tries_again_and_then_says_why_not(server, pack, tmp_path) -> None:
    server.status = [503, 500]
    install(pack, tmp_path / "e" / "1-x", lambda percent: None, pauses=(0.0, 0.0))
    server.status = [404] * 5
    with pytest.raises(InstallError, match="404"):
        install(pack, tmp_path / "e" / "2-x", lambda percent: None, pauses=(0.0, 0.0))


def test_a_stop_ends_the_download_and_keeps_what_came(server, pack, tmp_path) -> None:
    folder = tmp_path / "e" / "1-x"
    with pytest.raises(engine_install.StoppedError):
        install(pack, folder, lambda percent: None, stopped=lambda: engine_install.part_file(folder).exists())
    assert not folder.exists() and engine_install.part_file(folder).exists()


def test_a_file_the_user_downloaded_is_checked_against_the_lock(server, pack, tmp_path) -> None:
    folder, mine = tmp_path / "e" / "1-x", tmp_path / "mine.zip"
    mine.write_bytes(server.data)
    install(pack, folder, lambda percent: None, file=mine)
    assert intact(folder) and server.asked == [] and mine.exists()
    mine.write_bytes(server.data + b"x")
    with pytest.raises(InstallError, match="not the audio engine"):
        install(pack, folder, lambda percent: None, file=mine)
    assert intact(folder)  # the one that was there stays


@pytest.mark.parametrize("name", ["../evil", "/evil", "a/../../evil", "..\\evil", "C:evil"])
def test_a_pack_writes_nothing_outside_its_folder(tmp_path, name) -> None:
    data = make_zip(tmp_path / "p.zip", {name: b"x"})
    bad = Pack("", len(data), hashlib.sha256(data).hexdigest())
    with pytest.raises(InstallError):
        install(bad, tmp_path / "e" / "1-x", lambda percent: None, file=tmp_path / "p.zip")
    assert not (tmp_path / "e" / "evil").exists() and not (tmp_path / "evil").exists()


def test_files_that_are_not_what_the_manifest_says_are_refused(tmp_path) -> None:
    for files, manifest in (
        ({"snappy-engine": b"x"}, {"files": {"snappy-engine": "0" * 64}}),
        ({"snappy-engine": b"x"}, {"files": {}}),
        ({"a": b"x"}, {"files": {"a": hashlib.sha256(b"x").hexdigest(), "gone": "0" * 64}}),
    ):
        data = make_zip(tmp_path / "p.zip", files, manifest)
        bad = Pack("", len(data), hashlib.sha256(data).hexdigest())
        with pytest.raises(InstallError):
            install(bad, tmp_path / "e" / "1-x", lambda percent: None, file=tmp_path / "p.zip")


def test_intact_sees_changed_and_missing_files(server, pack, tmp_path) -> None:
    folder = tmp_path / "e" / "1-x"
    assert not intact(folder)
    install(pack, folder, lambda percent: None)
    (folder / "snappy-engine").write_bytes(b"y")
    assert not intact(folder)
    install(pack, folder, lambda percent: None)  # a repair takes the place of what is there
    assert intact(folder)
    (folder / "LICENSES" / "ffmpeg.txt").unlink()
    assert not intact(folder)


def test_a_folder_a_virus_scanner_holds_is_waited_for(server, pack, tmp_path, monkeypatch) -> None:
    """Windows moves no folder while a program reads a file in it, as scanners do right after the unpacking."""
    folder = tmp_path / "engine" / "1-x"
    move, refusals = os.replace, [PermissionError(13, "in use")] * 3

    def held(source, target) -> None:
        if refusals:
            raise refusals.pop()
        move(source, target)

    monkeypatch.setattr(engine_install, "HELD_PAUSE", 0.001)
    monkeypatch.setattr(os, "replace", held)
    install(pack, folder, lambda _percent: None)
    assert intact(folder) and refusals == []


def test_older_engines_go(tmp_path) -> None:
    for name in ("1-x", "2-x", "3-x.part"):
        (tmp_path / name).mkdir()
    (tmp_path / "1-x.zip.part").write_bytes(b"")
    remove_others(tmp_path / "2-x")
    assert [path.name for path in tmp_path.iterdir()] == ["2-x"]


def test_the_lock_names_the_pack_of_each_system(tmp_path) -> None:
    lock = tmp_path / "engine.lock.json"
    entry = {"url": "https://x/a.zip", "size": 3, "sha256": "ab"}
    lock.write_text(json.dumps({"version": "1", "packs": {"x86_64-linux": entry}}))
    assert load_pack(lock, "x86_64-linux") == Pack("https://x/a.zip", 3, "ab")
    with pytest.raises(InstallError, match="sparc-sunos"):
        load_pack(lock, "sparc-sunos")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "e" / "1-x"


def fails(pack: Pack, folder: Path, why: str, pauses: tuple[float, ...] = (0.0,)) -> None:
    with pytest.raises(InstallError) as caught:
        install(pack, folder, lambda _percent: None, pauses=pauses)
    assert why in str(caught.value)
    assert "urlopen" not in str(caught.value)  # Python's words, not the user's
    assert not folder.exists()


def works(pack: Pack, folder: Path) -> None:
    install(pack, folder, lambda _percent: None, pauses=(0.0, 0.0))
    assert intact(folder) and [path.name for path in folder.parent.iterdir()] == [folder.name]


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (reply(b"", 404), "could not be downloaded: HTTP Error 404: Not Found"),
        (reply(PORTAL, 502, Content_Type="text/html"), "could not be downloaded: HTTP Error 502: Bad Gateway"),
        (reply(PORTAL, Content_Type="text/html"), "could not be downloaded: the server sent something else"),
        (reply(PORTAL, length=None), "could not be downloaded: the server sent something else"),
        (reply(b""), "could not be downloaded: the connection ended early"),
        (redirect("/pack.zip"), "could not be downloaded: HTTP Error 302: "),
        (lambda handler: None, "could not be downloaded: Remote end closed connection without response"),
        (lambda handler: handler.wfile.write(b"not http at all\r\n\r\n"), "could not be downloaded: not http"),
        (silent, "could not be downloaded: timed out"),
    ],
    ids=["404", "502 with html", "portal", "portal, no length", "nothing", "loop", "no answer", "not http", "silent"],
)
def test_a_failed_download_says_why_and_keeps_what_came_before(
    server, pack, folder, monkeypatch, answer: Answer, why: str
) -> None:
    monkeypatch.setattr(engine_install, "TIMEOUT_SECONDS", 0.2)
    normal, server.script[:] = server.script[0], [answer]
    fails(pack, folder, why)
    assert not engine_install.part_file(folder).exists() or engine_install.part_file(folder).read_bytes() == b""
    folder.parent.mkdir(exist_ok=True)
    engine_install.part_file(folder).write_bytes(server.data[:7000])
    fails(pack, folder, why)
    assert engine_install.part_file(folder).read_bytes() == server.data[:7000]

    server.script[:], server.asked[:] = [normal], []
    monkeypatch.setattr(engine_install, "TIMEOUT_SECONDS", 10.0)
    works(pack, folder)
    assert server.ranges() == ["bytes=7000-"]


def test_no_connection(pack, folder, monkeypatch) -> None:
    fails(pack._replace(url=f"http://127.0.0.1:{refused_port()}/pack.zip"), folder, "could not be downloaded: [", ())
    no_such_name(monkeypatch)
    fails(pack._replace(url="http://engine.invalid/pack.zip"), folder, "Name or service not known")


def test_the_release_page_sends_it_on_to_another_host(server, pack, folder) -> None:
    """As GitHub does; the part that is there already counts there too."""
    page = FakeServer(redirect(server.pack_url))
    try:
        server.cut = [5000]
        works(pack._replace(url=f"{page.url}/download/pack.zip"), folder)
        assert server.ranges() == [None, "bytes=5000-"]
    finally:
        page.close()


def test_a_slow_download_that_goes_on_is_not_a_failure(server, pack, folder, monkeypatch) -> None:
    monkeypatch.setattr(engine_install, "TIMEOUT_SECONDS", 0.8)
    server.script[:] = [slow(server.data, len(server.data) // 10 + 1, 0.1)]
    install(pack, folder, lambda _percent: None, pauses=())  # ~1 s in all
    assert intact(folder)


def test_a_slow_download_can_be_stopped_at_any_moment(server, pack, folder) -> None:
    """Not only once its next 256 KB are there: that takes minutes on a bad line."""
    server.script[:] = [slow(server.data, 1000, 0.01)]
    part, told = engine_install.part_file(folder), []
    with pytest.raises(engine_install.StoppedError):
        install(pack, folder, told.append, stopped=lambda: part.exists() and part.stat().st_size > 0)
    assert 0 < part.stat().st_size < 100_000


def test_a_connection_that_goes_silent_is_taken_up_again(server, pack, folder, monkeypatch) -> None:
    monkeypatch.setattr(engine_install, "TIMEOUT_SECONDS", 0.2)
    server.script.insert(0, file(server.data, cut=300_000, stall=True))
    works(pack, folder)
    assert server.ranges() == [None, "bytes=300000-"]


def test_a_line_that_breaks_often_gets_there(server, pack, folder) -> None:
    """Only the tries that brought nothing count."""
    server.cut = [60_000] * 9
    install(pack, folder, lambda _percent: None, pauses=(0.0,))
    assert intact(folder) and len(server.asked) > 9


@pytest.mark.parametrize("length", [None, 1_000, 10_000_000], ids=["missing", "too short", "too long"])
def test_a_wrong_content_length(server, pack, folder, length: int | None) -> None:
    server.script.insert(0, reply(server.data, length=length))
    works(pack, folder)


def test_a_file_that_changed_since_the_first_part_is_fetched_whole(server, pack, folder) -> None:
    """Such a part never fits: what is put together from it is thrown away, and the user need not wait for it."""
    folder.parent.mkdir()
    engine_install.part_file(folder).write_bytes(b"PK" + bytes(4998))
    works(pack, folder)
    assert server.ranges() == ["bytes=5000-", None]


@pytest.mark.parametrize("answer", ["another range", 416])
def test_a_part_the_server_does_not_go_on_with_is_fetched_again(server, pack, folder, answer: object) -> None:
    folder.parent.mkdir()
    engine_install.part_file(folder).write_bytes(server.data[:5000])
    other = reply(server.data[9000:], 206, Content_Range=f"bytes 9000-{len(server.data) - 1}/{len(server.data)}")
    server.script.insert(0, reply(b"", 416) if answer == 416 else other)
    works(pack, folder)
    assert server.ranges() == ["bytes=5000-", None]


def test_a_wrong_file_on_the_server_is_fetched_once_and_then_refused(server, pack, folder) -> None:
    server.data = server.data[:-1] + b"\x01"
    fails(pack, folder, "damaged")
    assert len(server.asked) == 1 and list(folder.parent.iterdir()) == []


def test_an_answer_without_an_end_does_not_fill_the_disk(server, pack, folder) -> None:
    server.script[:] = [reply(server.data + bytes(20_000_000), length=None)]
    largest = 0

    def look() -> bool:
        nonlocal largest
        largest = max(largest, engine_install.part_file(folder).stat().st_size)
        return False

    with pytest.raises(InstallError, match="damaged"):
        install(pack, folder, lambda _percent: None, stopped=look)
    assert largest < pack.size + 2 * engine_install.CHUNK and list(folder.parent.iterdir()) == []


def test_without_room_on_the_disk_nothing_is_fetched(server, pack, folder, monkeypatch) -> None:
    usage = shutil.disk_usage(folder.anchor)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage._replace(free=pack.size * 2))
    folder.parent.mkdir()
    engine_install.part_file(folder).write_bytes(server.data[:5000])
    fails(pack, folder, "could not be installed: [Errno 28]")
    assert server.asked == [] and list(folder.parent.iterdir()) == []  # the room it took is given back
    monkeypatch.undo()
    works(pack, folder)


@pytest.mark.parametrize("when", ["download", "unpack"])
def test_a_disk_that_fills_up_meanwhile(server, pack, folder, monkeypatch, when: str) -> None:
    if when == "download":

        class Full(io.FileIO):
            def write(self, data, /) -> int:
                raise OSError(errno.ENOSPC, "No space left on device")

        def opened(path: Path, mode: str = "r", *args, **kwargs):
            full = path.name.endswith(".part") and mode in ("ab", "wb")
            return Full(path, mode) if full else open(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", opened)
    else:

        def extract(self, path) -> None:
            path.mkdir()
            (path / "half").write_bytes(b"x")
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(zipfile.ZipFile, "extractall", extract)
    fails(pack, folder, "could not be installed: [Errno 28] No space left on device")
    assert len(server.asked) == 1 and list(folder.parent.iterdir()) == []
    monkeypatch.undo()
    use_proxy(monkeypatch, None)
    works(pack, folder)


def test_a_folder_that_cannot_be_written(server, pack, folder) -> None:
    folder.parent.write_text("a file is in its place")
    fails(pack, folder, "could not be installed: ")
    folder.parent.unlink()
    if os.name == "posix" and os.geteuid() != 0:
        folder.parent.mkdir(mode=0o555)
        fails(pack, folder, "could not be installed: [Errno 13]")
        folder.parent.chmod(0o755)
    assert len(server.asked) <= 1
    works(pack, folder)


def test_a_file_the_user_has_removed_meanwhile(pack, folder, tmp_path) -> None:
    with pytest.raises(InstallError, match="could not be installed"):
        install(pack, folder, lambda _percent: None, file=tmp_path / "gone.zip")


def test_a_download_a_virus_scanner_holds_is_installed_all_the_same(server, pack, folder, monkeypatch) -> None:
    """Windows deletes no file another program reads."""
    unlink = Path.unlink

    def held(path: Path, missing_ok: bool = False) -> None:
        if path.name.endswith(".part"):
            raise PermissionError(13, "in use")
        unlink(path, missing_ok)

    monkeypatch.setattr(Path, "unlink", held)
    install(pack, folder, lambda _percent: None)
    assert intact(folder)


def test_a_certificate_nobody_vouches_for_is_refused(server, pack, folder, monkeypatch) -> None:
    secure = FakeServer(file(server.data), tls=True)
    try:
        there = pack._replace(url=f"{secure.url}/pack.zip")
        fails(there, folder, "certificate" if sys.platform != "linux" else "CERTIFICATE_VERIFY_FAILED")
        assert secure.asked == []
        if CAN_TRUST:
            monkeypatch.setenv("SSL_CERT_FILE", str(CERTIFICATE))
            works(there, folder)
    finally:
        secure.close()


def test_a_plain_proxy(server, pack, folder, monkeypatch) -> None:
    use_proxy(monkeypatch, server.url.replace("http://", "http://me:secret@"))
    server.cut = [5000]
    works(pack._replace(url="http://engine.invalid/pack.zip"), folder)
    assert [asked.path for asked in server.asked] == ["http://engine.invalid/pack.zip"] * 2
    assert server.ranges() == [None, "bytes=5000-"]
    assert server.asked[0].headers["Proxy-Authorization"] == "Basic bWU6c2VjcmV0"


@pytest.mark.skipif(not CAN_TRUST, reason="the system does not trust the test's certificate")
def test_a_proxy_for_https(server, pack, folder, monkeypatch) -> None:
    secure, proxy = FakeServer(file(server.data), tls=True), FakeServer(reply())
    proxy.tunnel = secure.port
    use_proxy(monkeypatch, proxy.url)
    monkeypatch.setenv("SSL_CERT_FILE", str(CERTIFICATE))
    try:
        works(pack._replace(url="https://engine.invalid/pack.zip"), folder)
        assert [(asked.method, asked.path) for asked in proxy.asked] == [("CONNECT", "engine.invalid:443")]
    finally:
        secure.close()
        proxy.close()


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("status", [403, 407], ids=["refuses", "wants a password"])
def test_a_proxy_that_does_not_let_through(server, pack, folder, monkeypatch, scheme: str, status: int) -> None:
    proxy = FakeServer(reply(b"ask the administrator", status, Proxy_Authenticate="Basic realm=x"))
    use_proxy(monkeypatch, proxy.url)
    try:
        fails(pack._replace(url=f"{scheme}://engine.invalid/pack.zip"), folder, f"{status}")
    finally:
        proxy.close()
    fails(pack, folder, "could not be downloaded: [", ())  # now it is not there at all
    use_proxy(monkeypatch, None)  # taken out in the system's settings: no restart is needed
    works(pack, folder)
