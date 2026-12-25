#!/usr/bin/env python3
"""The one task runner of Snappy Audio Editor (SPEC §10).

Run it with the Python of `.venv` (made by `setup`). Commands:

  setup              make .venv with the pinned dev tools and install ui/node_modules
  build-ffmpeg       build static FFmpeg 8.1.4 + LAME from pinned sources (Linux, macOS)
  build-praat        build static Praat 6.1.38 from parselmouth 0.4.7's sources (needs cmake)
  build-rnnoise      unpack the RNNoise 0.2 sources that the engine compiles
  build-litert       build static LiteRT 2.1.5 and fetch DPDFNet's model (needs cmake and git)
  build-sherpa       static sherpa-onnx 1.13.2 (Silero VAD, Spleeter) and the models, from the pinned release
  build              all of the above builds, the release engine and the UI bundles
  codegen            regenerate the contract types
  check              ruff, pyright, tsc, eslint, clippy, rustfmt, codegen freshness
  test               Python unit tests, cargo tests, vitest
  try                an Anki of its own (dist/try) with the add-on as it is now, to use by hand
  test-e2e           acceptance scenarios in real Anki (pytest args pass through)
  perf               speed limits P1-P12 in real Anki; --slack N multiplies every limit
  readme-pictures    take the pictures of README.md again, into docs/images/
  screenshots        suite #7: pictures of the UI's states beside the approved ones; --approve takes them as approved
  diff               suite #1: the original's own code and the engine on every clip of tests/corpus (SPEC §8.3)
  fuzz               suite #6 with cargo-fuzz: --seconds N for each target (needs `cargo install cargo-fuzz`)
  mutants            suite #13: mutation tests: python (mutmut), ui (Stryker), rust (cargo-mutants), or all of them
  pack-engine        dist/snappy-engine-<version>-<target>.zip from the release engine, with every license (SPEC §7)
  pack-addon         dist/*.ankiaddon; the engine packs it downloads are those in dist/ or, with --lock, another file's
  release-version    the tag a release of this code has; --engine: that of its engine
  acceptance-status  compare ACCEPTANCE.md ticks with the e2e tests that exist
  outdated           newer fix releases of the C libraries that open the users' files (weekly on GitHub)
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
ENGINE = ROOT / "engine"
DIST = ROOT / "dist"
WINDOWS = sys.platform == "win32"


def run(*args: str | Path, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(str(a) for a in args), flush=True)
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WINDOWS else "bin/python")


def node_tool(package: str, script: str) -> list[str]:
    path = UI / "node_modules" / package / script
    if not path.exists():
        raise SystemExit(f"{path} is missing: run `scripts/dev.py setup`")
    return ["node", str(path)]


def anki_python() -> str:
    """The Python with Anki for e2e and perf: SNAPPY_ANKI_PYTHON, .venv-tests/venv, or this one."""
    override = os.environ.get("SNAPPY_ANKI_PYTHON")
    if override:
        return override
    local = venv_python(ROOT / ".venv-tests" / "venv")
    return str(local) if local.exists() else sys.executable


def setup(_: argparse.Namespace) -> None:
    venv = ROOT / ".venv"
    if not venv_python(venv).exists():
        if shutil.which("uv"):
            run("uv", "venv", "-q", venv, "--python", "3.13")
        else:
            run(sys.executable, "-m", "venv", venv)
    if shutil.which("uv"):
        run("uv", "pip", "install", "-q", "--python", venv_python(venv), "-r", "requirements-dev.txt")
    else:
        run(venv_python(venv), "-m", "pip", "install", "-q", "-r", "requirements-dev.txt")
    npm = shutil.which("npm") or "npm"
    run(npm, "ci", "--no-audit", "--no-fund", cwd=UI)


def build_ffmpeg(_: argparse.Namespace) -> None:
    run("bash", ENGINE / "third_party" / "build_ffmpeg.sh")


def build_praat(_: argparse.Namespace) -> None:
    run("bash", ENGINE / "third_party" / "build_praat.sh")


def build_rnnoise(_: argparse.Namespace) -> None:
    run("bash", ENGINE / "third_party" / "build_rnnoise.sh")


def build_litert(_: argparse.Namespace) -> None:
    run("bash", ENGINE / "third_party" / "build_litert.sh")


def build_sherpa(_: argparse.Namespace) -> None:
    run("bash", ENGINE / "third_party" / "build_sherpa.sh")


def build(args: argparse.Namespace) -> None:
    build_ffmpeg(args)
    build_praat(args)
    build_rnnoise(args)
    build_litert(args)
    build_sherpa(args)
    run("cargo", "build", "--release", "--locked", "-p", "snappy-engine", cwd=ENGINE)
    node_tool("esbuild", "package.json")
    run("node", "build.mjs", cwd=UI)


def codegen(_: argparse.Namespace) -> None:
    run(sys.executable, "contracts/codegen.py")


def check(args: argparse.Namespace) -> None:
    run(sys.executable, "-m", "ruff", "check", ".")
    run(sys.executable, "-m", "ruff", "format", "--check", ".")
    run(*node_tool("pyright", "index.js"), "--pythonpath", sys.executable)
    run(sys.executable, "contracts/codegen.py", "--check")
    run(*node_tool("typescript", "bin/tsc"), "--noEmit", cwd=UI)
    run(*node_tool("eslint", "bin/eslint.js"), ".", cwd=UI)
    run("cargo", "fmt", "--all", "--check", cwd=ENGINE)
    if not args.no_rust_build:
        run("cargo", "clippy", "--locked", "--all-targets", "--", "-D", "warnings", cwd=ENGINE)


def test(args: argparse.Namespace) -> None:
    run(sys.executable, "-m", "pytest", "-q", "tests/unit")
    run(*node_tool("vitest", "vitest.mjs"), "run", cwd=UI)
    if not args.no_rust_build:
        run("cargo", "test", "--locked", "-q", cwd=ENGINE)


def _anki_env(desktop: bool) -> dict[str, str]:
    """Offscreen by default, so no windows open; --desktop lets Anki choose, as for users."""
    env = dict(os.environ)
    if not desktop:
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
    return env


def _offscreen_env(desktop: bool) -> dict[str, str]:
    env = _anki_env(desktop)
    if env.get("QT_QPA_PLATFORM") == "offscreen":
        # Offscreen Qt keeps losing Chromium's GL contexts, and real <audio> playback then crashes the in-process
        # GPU thread now and then (SIGSEGV in Chrome_InProcGpuThread, about 1 run in 3). Users have a real platform.
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(
            filter(None, [env.get("QTWEBENGINE_CHROMIUM_FLAGS"), "--disable-gpu"])
        )
    return _unheard(env)


SILENT = "snappy_tests"


def _unheard(env: dict[str, str]) -> dict[str, str]:
    """The tests really play their sounds, but on an output of their own that nobody hears: who works at the computer
    meanwhile is not disturbed. Only where PulseAudio or PipeWire runs; their own default output stays as it is."""
    pactl = shutil.which("pactl")
    if pactl is None or "PULSE_SINK" in env:
        return env

    def ask(*args: str) -> str | None:
        found = subprocess.run([pactl, *args], capture_output=True, text=True, check=False)
        return found.stdout.strip() if found.returncode == 0 else None

    sinks, usual = ask("list", "short", "sinks"), ask("get-default-sink")
    if sinks is None:
        return env  # no sound server, as on GitHub's machines
    if SILENT not in sinks:
        name = "sink_properties=device.description=Snappy-tests-silent"
        if ask("load-module", "module-null-sink", f"sink_name={SILENT}", name) is None:
            return env
        if usual and ask("get-default-sink") != usual:
            ask("set-default-sink", usual)
    return {**env, "PULSE_SINK": SILENT}


def test_e2e(args: argparse.Namespace) -> None:
    env = _offscreen_env(args.desktop)
    run(
        anki_python(),
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        *([] if any(part.startswith("tests/") for part in args.rest) else ["tests/e2e"]),
        *args.rest,
        env=env,
    )


def perf(args: argparse.Namespace) -> None:
    env = _offscreen_env(args.desktop)
    env["SNAPPY_PERF_SLACK"] = str(args.slack)
    run(anki_python(), "-m", "pytest", "-q", "-p", "no:randomly", "tests/perf", *args.rest, env=env)


def screenshots(args: argparse.Namespace) -> None:
    env = dict(os.environ) | {"SNAPPY_APPROVE": "1" if args.approve else ""}
    options = ("-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-W", "ignore")
    run(anki_python(), *options, "tests/screenshots", *args.rest, env=env)


def readme_pictures(args: argparse.Namespace) -> None:
    options = ("-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-W", "ignore")
    run(anki_python(), *options, "tests/readme/readme_pictures.py", *args.rest, env=_anki_env(False))


TEST_LINE = re.compile(r"^\s*- \[( |x)\] `(test_\w+)`")


def acceptance_status(_: argparse.Namespace) -> None:
    ticked: dict[str, bool] = {}
    renamed: dict[str, str] = {}  # `test_old` (as `test_new`)
    for line in (ROOT / "docs" / "spec" / "ACCEPTANCE.md").read_text().splitlines():
        match = TEST_LINE.match(line)
        if match:
            ticked[match.group(2)] = match.group(1) == "x"
            if new := re.search(r"\(as `(test_\w+)`\)", line):
                renamed[match.group(2)] = new.group(1)
    present = {
        name
        for path in (ROOT / "tests" / "e2e").glob("test_*.py")
        for name in re.findall(r"^def (test_\w+)", path.read_text(), re.MULTILINE)
    }
    present |= {old for old, new in renamed.items() if new in present}
    done = sum(ticked.values())
    print(f"{done}/{len(ticked)} scenarios ticked; {len(present & ticked.keys())} ported tests exist")
    missing = sorted(name for name, tick in ticked.items() if tick and name not in present)
    unticked = sorted(name for name, tick in ticked.items() if not tick and name in present)
    for name in missing:
        print(f"ticked without a test: {name}")
    for name in unticked:
        print(f"ported but not ticked: {name}")
    if missing:
        raise SystemExit(1)


def diff(args: argparse.Namespace) -> None:
    run(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-W", "ignore", "tests/diff", *args.rest)


FUZZ_EXTENSIONS = ("mp3", "wav", "ogg", "opus", "flac", "m4a", "webm", "mp4")  # as in fuzz_targets/media.rs
FUZZ_SEEDS = {
    "protocol": [
        b'{"id":1,"method":"probe","params":{"path":"a.mp3"},"lane":"background","key":"1:0"}',
        b'{"id":2,"method":"render","params":{"source":"a.mp3","output_dir":"b","output_stem":"c","format":"source",'
        b'"steps":[{"op":"speed","factor":1.5},{"op":"volume","db":3}]}}',
        b'{"control":"cancel","id":2}',
        b'{"control":"shutdown"}',
    ]
}


def fuzz(args: argparse.Namespace) -> None:
    clips = [
        path
        for path in sorted((ROOT / "tests" / "e2e" / "fixtures" / "audio").iterdir())
        if path.suffix[1:] in FUZZ_EXTENSIONS
    ]
    seeds = FUZZ_SEEDS | {
        "media": [bytes([FUZZ_EXTENSIONS.index(clip.suffix[1:])]) + clip.read_bytes()[: 1 << 16] for clip in clips]
    }
    # cargo-fuzz asks for nightly's flags; the pinned compiler takes them too.
    env = {**os.environ, "RUSTC_BOOTSTRAP": "1"}
    for target, files in seeds.items():
        corpus = ENGINE / "fuzz" / "corpus" / target
        corpus.mkdir(parents=True, exist_ok=True)
        for number, data in enumerate(files):
            (corpus / f"seed{number}").write_bytes(data)
        limits = (f"-max_total_time={args.seconds}", "-timeout=30", "-rss_limit_mb=4096", "-max_len=70000")
        run("cargo", "fuzz", "run", target, "--", *limits, "-print_final_stats=1", cwd=ENGINE, env=env)


def mutants(args: argparse.Namespace) -> None:
    import mutants

    mutants.main([args.part] if args.part else ["python", "ui", "rust"], args.jobs, args.package or [])


def try_out(args: argparse.Namespace) -> None:
    import try_out

    try_out.main(anki_python(), this_target(), args.fresh, args.packed)


def this_target() -> str:
    system = {"darwin": "darwin", "win32": "win32"}.get(sys.platform, "linux")
    machine = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    return f"{machine}-{system}"


def pack_engine(_: argparse.Namespace) -> None:
    import release

    binary = ENGINE / "target" / "release" / ("snappy-engine.exe" if WINDOWS else "snappy-engine")
    print(release.pack_engine(binary, this_target(), DIST))


def release_version(args: argparse.Namespace) -> None:
    import release

    print(f"engine-v{release.constant('ENGINE_VERSION')}" if args.engine else f"v{release.constant('VERSION')}")


def pack_addon(args: argparse.Namespace) -> None:
    import release

    engine_lock = args.lock
    if engine_lock is None:
        engine_lock = DIST / "engine.lock.json"
        packs = list(DIST.glob(f"snappy-engine-{release.constant('ENGINE_VERSION')}-*.zip"))
        engine_lock.write_text(release.lock(packs), encoding="utf-8")
    made = release.pack_addon(engine_lock, DIST, args.tag)
    print(made, made.stat().st_size, "bytes")


def outdated(_args: argparse.Namespace) -> None:
    import outdated as libraries

    if behind := libraries.check():
        raise SystemExit("\n".join(["Newer releases, perhaps with fixes for broken files:", *behind]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, func in [
        ("setup", setup),
        ("build-ffmpeg", build_ffmpeg),
        ("build-praat", build_praat),
        ("build-rnnoise", build_rnnoise),
        ("build-litert", build_litert),
        ("build-sherpa", build_sherpa),
        ("build", build),
        ("codegen", codegen),
        ("pack-engine", pack_engine),
        ("acceptance-status", acceptance_status),
        ("outdated", outdated),
    ]:
        commands.add_parser(name).set_defaults(func=func)
    sub = commands.add_parser("diff")
    sub.add_argument("rest", nargs=argparse.REMAINDER)
    sub.set_defaults(func=diff)
    sub = commands.add_parser("fuzz")
    sub.add_argument("--seconds", type=int, default=600)
    sub.set_defaults(func=fuzz)
    sub = commands.add_parser("mutants")
    sub.add_argument("part", nargs="?", choices=["python", "ui", "rust"])
    sub.add_argument("--jobs", type=int, default=2)
    sub.add_argument("--package", action="append", help="rust: only this crate, e.g. snappy-ops")
    sub.set_defaults(func=mutants)
    for name, func in [("check", check), ("test", test)]:
        sub = commands.add_parser(name)
        sub.add_argument("--no-rust-build", action="store_true", help="skip cargo (no FFmpeg build on this OS yet)")
        sub.set_defaults(func=func)
    sub = commands.add_parser("pack-addon")
    sub.add_argument("--lock", type=Path, help="the engine.lock.json to put in, when dist/ has no packs of its own")
    sub.add_argument("--tag", default="", help="what is being released: must be the version the code has")
    sub.set_defaults(func=pack_addon)
    sub = commands.add_parser("release-version")
    sub.add_argument("--engine", action="store_true")
    sub.set_defaults(func=release_version)
    sub = commands.add_parser("test-e2e")
    sub.add_argument("--desktop", action="store_true", help="real windows on this display, not offscreen")
    sub.add_argument("rest", nargs=argparse.REMAINDER)
    sub.set_defaults(func=test_e2e)
    sub = commands.add_parser("perf")
    sub.add_argument("--slack", type=float, default=1.0, help="multiply every limit (CI uses 3)")
    sub.add_argument("--desktop", action="store_true", help="real windows on this display, not offscreen")
    sub.add_argument("rest", nargs=argparse.REMAINDER)
    sub.set_defaults(func=perf)
    sub = commands.add_parser("try")
    sub.add_argument("--fresh", action="store_true", help="forget the last one's profile, notes and settings")
    sub.add_argument("--packed", type=Path, metavar="FOLDER", help="the release that GitHub packed")
    sub.set_defaults(func=try_out)
    sub = commands.add_parser("readme-pictures")
    sub.add_argument("rest", nargs=argparse.REMAINDER)
    sub.set_defaults(func=readme_pictures)
    sub = commands.add_parser("screenshots")
    sub.add_argument("--approve", action="store_true", help="the pictures as they are now become the approved ones")
    sub.add_argument("rest", nargs=argparse.REMAINDER)
    sub.set_defaults(func=screenshots)
    args, unknown = parser.parse_known_args()
    if unknown and not hasattr(args, "rest"):
        parser.error("unrecognized arguments: " + " ".join(unknown))
    if hasattr(args, "rest"):
        args.rest = unknown + args.rest
    args.func(args)


if __name__ == "__main__":
    main()
