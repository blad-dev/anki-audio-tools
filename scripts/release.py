"""What a release consists of (SPEC §7): the engine pack of a system, engine.lock.json and the `.ankiaddon`.

`dev.py pack-engine` and `dev.py pack-addon` run this; .github/workflows/release.yml calls them on a tag."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterable, Iterator
from http.client import HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addon" / "snappy_audio_editor"
THIRD_PARTY = ROOT / "engine" / "third_party"
REPOSITORY = "https://github.com/blad-dev/snappy-audio-editor"
TARGETS = ("x86_64-linux", "x86_64-win32", "aarch64-darwin", "x86_64-darwin")  # a release has all of D3
MAX_ADDON_BYTES = 2_000_000
LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")
CODE = (".c", ".cc", ".cpp", ".go", ".h", ".html", ".py", ".rs", ".sh")
EXPECTED = ("ffmpeg", "lame", "libogg", "libvorbis", "opus", "rnnoise", "praat", "litert/litert", "litert/tensorflow")
NOT_SHIPPED = ("__pycache__", "user_files", "aqe_artifacts", "meta.json", "editor-test.js")
WAITS = (5, 15, 30, 60)  # seconds before a download is tried again
NEEDED = (
    "__init__.py",
    "manifest.json",
    "config.json",
    "engine.lock.json",
    "release_info.json",
    "LICENSE",
    "COPYING",
    "THIRD_PARTY_NOTICES.md",
    "locales/de.json",
    "web/editor-core.js",
    "web/editor-lazy.js",
    "web/dialogs.js",
    "web/de/editor-core.js",
)
Files = dict[str, bytes]


class ReleaseError(Exception):
    pass


def constant(name: str) -> str:
    for line in (ADDON / "runtime.py").read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{name} = "):
            return line.split('"')[1]
    raise ReleaseError(f"runtime.py has no {name}")


def write_zip(path: Path, files: Files, programs: tuple[str, ...] = ()) -> None:
    """The same files always make the same bytes, so a checksum says something about them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as made:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = (0o100755 if name in programs else 0o100644) << 16
            made.writestr(entry, files[name])


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


# --- the engine pack ----------------------------------------------------------------------------


def pack_engine(binary: Path, target: str, out: Path) -> Path:
    """`snappy-engine-<version>-<target>.zip`: the program, every license, and what it was built from."""
    version = constant("ENGINE_VERSION")
    program = "snappy-engine.exe" if target.endswith("win32") else "snappy-engine"
    files = {program: binary.read_bytes(), **{f"LICENSES/{name}": text for name, text in licenses(target).items()}}
    files |= {path.name: path.read_bytes() for path in libraries(target)}
    files["manifest.json"] = json.dumps(
        {
            "version": version,
            "target": target,
            "files": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())},
        },
        indent=1,
    ).encode()
    path = out / f"snappy-engine-{version}-{target}.zip"
    write_zip(path, files, (program,))
    return path


def build_folder(target: str) -> Path:
    return THIRD_PARTY / "build" / target.replace("win32", "windows")


def libraries(target: str) -> list[Path]:
    """What is not inside the program: on Windows, two DLLs (third_party/windows/)."""
    return sorted(build_folder(target).glob("*/lib/*.dll")) if target.endswith("win32") else []


def licenses(target: str) -> Files:
    commit = git("rev-parse", "HEAD")
    found: Files = {
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "COPYING": (ROOT / "COPYING").read_bytes(),
        "SOURCES.txt": (
            f"The source of this program: {REPOSITORY}/tree/{commit}\n"
            "The libraries it is linked with are built from the sources that source/sources.lock names, by the\n"
            "scripts beside it. The Rust libraries and their versions are in source/Cargo.lock.\n"
            f"Copies of those sources: {REPOSITORY}/releases/tag/engine-v{constant('ENGINE_VERSION')}\n"
        ).encode(),
        "source/Cargo.lock": (ROOT / "engine" / "Cargo.lock").read_bytes(),
    }
    for name in git("ls-files", str(THIRD_PARTY)).splitlines():
        found[f"source/{Path(name).relative_to('engine/third_party').as_posix()}"] = (ROOT / name).read_bytes()
    build = build_folder(target)
    for folder in library_sources(build / "src"):
        for path in _texts(folder.rglob("*")):  # parselmouth has its libraries' below its own
            found[f"{folder.name}/{path.relative_to(folder).as_posix()}"] = path.read_bytes()
    litert = build / "litert" / "licenses"
    for path in sorted(litert.rglob("*")):
        if path.is_file():
            found[f"litert/{path.relative_to(litert).as_posix()}"] = path.read_bytes()
    found |= {f"prebuilt/{name}": text for name, text in _pinned().items()}
    found |= {f"rust/{name}": text for name, text in _crates()}
    for part in EXPECTED:
        if not any(name.startswith(part) for name in found):
            raise ReleaseError(f"no license text of {part}: build engine/third_party first")
    return found


def library_sources(unpacked: Path) -> list[Path]:
    """The folders in ``unpacked`` of what sources.lock names: an older version of a library may lie beside them."""
    lines = (THIRD_PARTY / "sources.lock").read_text(encoding="utf-8").splitlines()
    archives = [line.split()[2].rpartition("/")[2] for line in lines if line and not line.startswith("#")]
    return sorted(unpacked / name.rpartition(".tar.")[0] for name in archives if name.endswith((".tar.gz", ".tar.xz")))


def _texts(paths: Iterable[Path]) -> list[Path]:
    return sorted(
        path
        for path in paths
        if path.name.upper().startswith(LICENSE_NAMES) and path.suffix not in CODE and path.is_file()
    )


def download(url: str) -> bytes:
    """What is at ``url``. A server that is busy or does not answer is asked again: a build takes half an hour."""
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(url, timeout=60) as answer:
                return answer.read()
        except (OSError, HTTPException) as error:  # HTTPError is an OSError, an answer that breaks off is none
            gone = isinstance(error, urllib.error.HTTPError) and error.code < 500 and error.code not in (408, 429)
            if wait is None or gone:
                raise
            print(f"{url}: {error}; again in {wait} s")
            time.sleep(wait)
    raise AssertionError


def _pinned() -> Files:
    """The texts of what is linked prebuilt and of the models, from their projects."""
    cache = THIRD_PARTY / "build" / "downloads" / "licenses"
    cache.mkdir(parents=True, exist_ok=True)
    found: Files = {}
    for line in (THIRD_PARTY / "licenses.lock").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        name, url, wanted = line.split()
        path = cache / name
        if not path.exists():
            path.write_bytes(download(url))
        found[name] = path.read_bytes()
        if hashlib.sha256(found[name]).hexdigest() != wanted:
            path.unlink()
            raise ReleaseError(f"{url} is not what licenses.lock says")
    return found


def _crates() -> Iterator[tuple[str, bytes]]:
    """The Rust libraries that are linked in, each with its license."""
    command = ["cargo", "metadata", "--format-version", "1", "--locked"]
    told = subprocess.run(command, cwd=ROOT / "engine", check=True, capture_output=True, text=True).stdout
    metadata = json.loads(told)
    packages = {package["id"]: package for package in metadata["packages"]}
    nodes = {node["id"]: node["deps"] for node in metadata["resolve"]["nodes"]}
    left = [key for key, package in packages.items() if package["name"] == "snappy-engine"]
    linked: set[str] = set()
    while left:
        key = left.pop()
        if key not in linked:
            linked.add(key)
            left += [dep["pkg"] for dep in nodes[key] if any(kind["kind"] is None for kind in dep["dep_kinds"])]
    index = []
    for package in sorted((packages[key] for key in linked), key=lambda each: (each["name"], each["version"])):
        if package["source"] is None:
            continue  # ours
        name = f"{package['name']}-{package['version']}"
        index.append(f"{name}: {package['license']}, {package['repository'] or package['source']}")
        for path in _texts(Path(package["manifest_path"]).parent.iterdir()):
            yield f"{name}/{path.name}", path.read_bytes()
    yield "INDEX.txt", ("\n".join(index) + "\n").encode()


# --- the add-on ----------------------------------------------------------------------------------


def lock(packs: list[Path]) -> str:
    """engine.lock.json for ``packs``, as they will stand on the release page."""
    version = constant("ENGINE_VERSION")
    prefix = f"snappy-engine-{version}-"
    entries = {}
    for path in sorted(packs):
        if not path.name.startswith(prefix):
            raise ReleaseError(f"{path.name} is not of engine {version}")
        data = path.read_bytes()
        entries[path.stem.removeprefix(prefix)] = {
            "url": f"{REPOSITORY}/releases/download/engine-v{version}/{path.name}",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    return json.dumps({"version": version, "packs": entries}, indent=2) + "\n"


def addon_files() -> dict[str, Path]:
    """What of the add-on's folder is shipped; the e2e tests run on the same."""
    found = {path.relative_to(ADDON): path for path in ADDON.rglob("*") if path.is_file()}
    return {name.as_posix(): path for name, path in found.items() if not set(name.parts) & set(NOT_SHIPPED)}


def pack_addon(engine_lock: Path, out: Path, tag: str = "") -> Path:
    """The `.ankiaddon`. ``tag``: what is released, checked against the version the code has."""
    version = constant("VERSION")
    if tag and tag != f"v{version}":
        raise ReleaseError(f"the tag is {tag}, but runtime.py says {version}")
    locked = json.loads(engine_lock.read_text(encoding="utf-8"))
    if locked["version"] != constant("ENGINE_VERSION") or not locked["packs"]:
        raise ReleaseError(f"{engine_lock} names no packs of engine {constant('ENGINE_VERSION')}")
    if tag and (without := [name for name in TARGETS if name not in locked["packs"]]):
        raise ReleaseError(f"no engine for {', '.join(without)}")
    commit, _, message = git("show", "-s", "--format=%H%n%B", "HEAD").partition("\n")
    files = {name: path.read_bytes() for name, path in addon_files().items()}
    files |= {name: (ROOT / name).read_bytes() for name in ("LICENSE", "COPYING")}
    files["engine.lock.json"] = engine_lock.read_bytes()
    files["release_info.json"] = json.dumps(
        {"commit_hash": commit, "commit_message": message.strip()}, indent=2, ensure_ascii=False
    ).encode()
    if missing := [name for name in NEEDED if name not in files]:
        raise ReleaseError(f"not there: {', '.join(missing)}; build the UI first")
    path = out / f"snappy-audio-editor-{version}.ankiaddon"
    write_zip(path, files)
    if path.stat().st_size > MAX_ADDON_BYTES:
        raise ReleaseError(f"{path.name} has {path.stat().st_size} bytes, over {MAX_ADDON_BYTES} (SPEC §7)")
    return path
