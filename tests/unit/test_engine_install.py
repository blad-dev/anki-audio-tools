"""The engine pack: download, check, unpack (F-RUN-01, SPEC §7). A small local server stands for GitHub."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import random
import re
import threading
import zipfile
from pathlib import Path

import pytest
from snappy_audio_editor import engine_install
from snappy_audio_editor.engine_install import InstallError, Pack, install, intact, load_pack, remove_others

BINARY = random.Random(1).randbytes(600_000)


def make_zip(path: Path, files: dict[str, bytes], manifest: dict | None = None) -> bytes:
    sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, data in files.items():
            pack.writestr(name, data)
        pack.writestr("manifest.json", json.dumps(manifest or {"version": "1", "target": "x", "files": sums}))
    return path.read_bytes()


class Server:
    """Serves ``data`` with Range; ``cut`` ends the first answers after that many bytes, ``status`` refuses them."""

    def __init__(self, data: bytes) -> None:
        self.data, self.cut, self.status, self.ranges = data, [], [], True
        self.asked: list[str | None] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                wanted = self.headers.get("Range")
                outer.asked.append(wanted)
                if outer.status:
                    self.send_error(outer.status.pop(0))
                    return
                start = 0
                if wanted and outer.ranges:
                    match = re.fullmatch(r"bytes=(\d+)-", wanted)
                    assert match
                    start = int(match[1])
                    if start >= len(outer.data):
                        self.send_error(416)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(outer.data) - 1}/{len(outer.data)}")
                else:
                    self.send_response(200)
                body = outer.data[start:]
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: outer.cut.pop(0)] if outer.cut else body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/pack.zip"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def server(tmp_path: Path):
    data = make_zip(tmp_path / "made.zip", {"snappy-engine": BINARY, "LICENSES/ffmpeg.txt": b"LGPL"})
    served = Server(data)
    yield served
    served.http.shutdown()


@pytest.fixture
def pack(server: Server) -> Pack:
    return Pack(server.url, len(server.data), hashlib.sha256(server.data).hexdigest())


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
    assert server.asked[0] is None and server.asked[1] == "bytes=5000-" and server.asked[2] == "bytes=5100-"


def test_a_download_of_an_earlier_session_goes_on(server, pack, tmp_path) -> None:
    folder = tmp_path / "e" / "1-x"
    folder.parent.mkdir()
    engine_install.part_file(folder).write_bytes(server.data[:1000])
    install(pack, folder, lambda percent: None)
    assert server.asked == ["bytes=1000-"] and intact(folder)


def test_a_server_without_ranges_sends_it_all_again(server, pack, tmp_path) -> None:
    server.ranges, server.cut = False, [1000]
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
