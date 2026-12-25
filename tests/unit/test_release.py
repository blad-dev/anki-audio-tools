"""What a release is made of (SPEC §7): the pack must be one that the add-on installs, the add-on must be complete."""

from __future__ import annotations

import io
import json
import shutil
import sys
import zipfile
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from snappy_audio_editor import engine_install

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import release

ENGINE = release.constant("ENGINE_VERSION")
VERSION = release.constant("VERSION")


@pytest.fixture
def pack(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(release, "licenses", lambda _target: {"LICENSE": b"ours", "rust/a-1/LICENSE-MIT": b"theirs"})
    binary = tmp_path / "built"
    binary.write_bytes(b"\x7fELF program")
    return release.pack_engine(binary, "x86_64-linux", tmp_path / "dist")


def test_the_add_on_installs_the_pack_that_the_lock_names(pack, tmp_path):
    locked = json.loads(release.lock([pack]))
    assert locked["version"] == ENGINE
    entry = locked["packs"]["x86_64-linux"]
    assert entry["url"].endswith(f"/releases/download/engine-v{ENGINE}/snappy-engine-{ENGINE}-x86_64-linux.zip")

    lock_file = tmp_path / "engine.lock.json"
    lock_file.write_text(release.lock([pack]), encoding="utf-8")
    wanted = engine_install.load_pack(lock_file, "x86_64-linux")
    folder = tmp_path / "engine" / f"{ENGINE}-x86_64-linux"
    engine_install.install(wanted, folder, lambda _percent: None, file=pack)
    assert (folder / "snappy-engine").read_bytes() == b"\x7fELF program"
    assert (folder / "snappy-engine").stat().st_mode & 0o111 or sys.platform == "win32"
    assert (folder / "LICENSES" / "rust" / "a-1" / "LICENSE-MIT").read_bytes() == b"theirs"
    assert engine_install.intact(folder)


def test_the_same_files_make_the_same_archive(tmp_path):
    for name in ("one.zip", "two.zip"):
        release.write_zip(tmp_path / name, {"b": b"2", "a": b"1"}, ("a",))
    assert (tmp_path / "one.zip").read_bytes() == (tmp_path / "two.zip").read_bytes()


def test_a_pack_of_another_engine_is_refused(tmp_path):
    other = tmp_path / "snappy-engine-0.0.9-x86_64-linux.zip"
    other.write_bytes(b"")
    with pytest.raises(release.ReleaseError, match=r"0\.0\.9"):
        release.lock([other])


@pytest.fixture
def addon(tmp_path, monkeypatch) -> Path:
    """A small add-on folder in the place of the real one, whose web folder may not be built."""
    folder = tmp_path / "addon"
    (folder / "__pycache__").mkdir(parents=True)
    (folder / "user_files" / "engine").mkdir(parents=True)
    for name in (*release.NEEDED, "__pycache__/a.pyc", "user_files/engine/big", "meta.json", "web/editor-test.js"):
        if name not in ("LICENSE", "COPYING", "release_info.json"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(name, encoding="utf-8")
    versions = {"VERSION": VERSION, "ENGINE_VERSION": ENGINE}
    monkeypatch.setattr(release, "ADDON", folder)
    monkeypatch.setattr(release, "constant", versions.__getitem__)
    return folder


def test_the_add_on_has_all_it_needs_and_nothing_of_this_computer(addon, pack, tmp_path):
    lock_file = tmp_path / "lock.json"
    packs = [shutil.copy(pack, tmp_path / pack.name.replace("x86_64-linux", target)) for target in release.TARGETS]
    lock_file.write_text(release.lock(packs), encoding="utf-8")
    made = release.pack_addon(lock_file, tmp_path / "out", f"v{VERSION}")
    with zipfile.ZipFile(made) as archive:
        assert sorted(archive.namelist()) == sorted(release.NEEDED)
        assert archive.read("engine.lock.json") == lock_file.read_bytes()
        info = json.loads(archive.read("release_info.json"))
    assert len(info["commit_hash"]) == 40 and info["commit_message"]


def test_no_release_with_a_wrong_tag_without_packs_or_unbuilt(addon, pack, tmp_path):
    lock_file = tmp_path / "lock.json"
    lock_file.write_text(json.dumps({"version": ENGINE, "packs": {}}), encoding="utf-8")
    with pytest.raises(release.ReleaseError, match="names no packs"):
        release.pack_addon(lock_file, tmp_path)
    lock_file.write_text(release.lock([pack]), encoding="utf-8")
    with pytest.raises(release.ReleaseError, match=r"the tag is v0\.0\.1"):
        release.pack_addon(lock_file, tmp_path, "v0.0.1")
    with pytest.raises(release.ReleaseError, match="no engine for x86_64-win32, aarch64-darwin, x86_64-darwin"):
        release.pack_addon(lock_file, tmp_path, f"v{VERSION}")
    (addon / "web" / "dialogs.js").unlink()
    with pytest.raises(release.ReleaseError, match=r"web/dialogs\.js"):
        release.pack_addon(lock_file, tmp_path)


def test_an_add_on_over_2_mb_is_refused(addon, pack, tmp_path, monkeypatch):
    lock_file = tmp_path / "lock.json"
    lock_file.write_text(release.lock([pack]), encoding="utf-8")
    monkeypatch.setattr(release, "MAX_ADDON_BYTES", 100)
    with pytest.raises(release.ReleaseError, match="over 100"):
        release.pack_addon(lock_file, tmp_path)


def test_a_library_of_an_older_build_is_not_named(tmp_path: Path) -> None:
    """GitHub's cache keeps the sources of every version that was ever built there."""
    for name in ("ffmpeg-0.0.1", *(path.name for path in release.library_sources(tmp_path))):
        (tmp_path / name).mkdir()
    named = [path.name.rpartition("-")[0] for path in release.library_sources(tmp_path) if path.is_dir()]
    assert named == ["ffmpeg", "lame", "libogg", "libvorbis", "nasm", "opus", "praat_parselmouth", "rnnoise"]
    assert not any(path.name == "ffmpeg-0.0.1" for path in release.library_sources(tmp_path))


def server(monkeypatch: pytest.MonkeyPatch, *answers: bytes | Exception) -> list[float]:
    """Answers one request after another; the returned list gets each wait between them."""
    left, waits = list(answers), []

    def urlopen(_url: str, timeout: float) -> io.BytesIO:
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(release.time, "sleep", waits.append)
    return waits


def http(code: int) -> HTTPError:
    return HTTPError("https://x", code, "no", Message(), None)


def test_a_busy_server_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    waits = server(monkeypatch, http(503), http(429), URLError("reset"), IncompleteRead(b"te"), b"text")
    assert release.download("https://x") == b"text"
    assert waits == list(release.WAITS)


def test_a_server_that_stays_busy_fails_the_build(monkeypatch: pytest.MonkeyPatch) -> None:
    waits = server(monkeypatch, *[http(503)] * (len(release.WAITS) + 1))
    with pytest.raises(HTTPError):
        release.download("https://x")
    assert waits == list(release.WAITS)


def test_a_page_that_is_gone_fails_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    waits = server(monkeypatch, http(404))
    with pytest.raises(HTTPError):
        release.download("https://x")
    assert waits == []
