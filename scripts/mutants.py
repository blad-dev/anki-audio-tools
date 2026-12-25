"""Suite #13 (SPEC §8.4): mutation tests, run by `dev.py mutants`.

Each tool changes one thing at a time in the code (a mutant) and runs the unit tests; a change that no test notices
survives. A survivor is either a missing test or a change that makes no difference: tests/mutation/explained.toml lists
the latter with their reasons, and any other survivor fails the run. The tools live in .mutation/, not in .venv or
ui/node_modules; nothing else uses them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".mutation"
CONFIG = ROOT / "tests" / "mutation"
EXPLAINED = CONFIG / "explained.toml"

MUTMUT = ("mutmut==3.10.0", "pytest==9.0.3")
STRYKER = ("@stryker-mutator/core@10.2.0", "@stryker-mutator/vitest-runner@10.2.0")
CARGO_MUTANTS = "27.1.0"

# The state logic of ui/src: whole files, or the functions of a file whose rest is texts, styles or DOM.
UI: dict[str, tuple[str, ...]] = {
    "editor/viewport.ts": (),
    "editor/region.ts": (),
    "editor/seekable.ts": (),
    "editor/links.ts": (),
    "editor/caret.ts": (),
    "shared/t.ts": (),
    "editor/options.ts": ("pauseNumbersOf", "pausePreset", "pauseNumber", "clampCap"),
    "editor/markers.ts": ("defaultMarkers", "toggleMarker", "shiftEdge"),
    "editor/align.ts": (),
    "editor/closeness.ts": (),
    "editor/graph-options.ts": ("clampDropouts",),
    "editor/graph-model.ts": (
        "formatTime",
        "axisLabels",
        "pitchAxisLabels",
        "axisTicks",
        "pitchAt",
        "columnPeaks",
        "pitchRuns",
        "graphModel",
    ),
    "editor/shared.ts": (
        "needsEngine",
        "isEdit",
        "isChoice",
        "formatLabel",
        "mediaUrl",
    ),
    "editor/review.ts": ("heavy",),
    "editor/tooltip.ts": ("tooltipText",),
    "editor/titles.ts": ("convertTitle", "denoiseTitle", "compressTitle"),
    "editor/core.ts": ("shortName", "emptyHistory"),
    "editor/toolbar.ts": ("isStep", "isTake", "isOwn"),
    "editor/menu-specs.ts": ("numberKey", "clampNumber", "isNumberKind"),
    "dialogs/operations.ts": ("operationLabel", "stepParameters"),
    "dialogs/settings-presets.ts": ("graphParameters", "withOwn"),
    "dialogs/settings-triggers.ts": ("presetOf", "writes", "draws", "settleRules", "sameType"),
}


class Mutant(NamedTuple):
    where: str
    change: str
    status: str


def run(*args: str | Path, cwd: Path = ROOT, env: dict[str, str] | None = None, ok: tuple[int, ...] = (0,)) -> None:
    print("+", " ".join(str(a) for a in args), flush=True)
    code = subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=False).returncode
    if code not in ok:
        raise SystemExit(code or 1)


def changed(old: str, new: str) -> str:
    """What differs, on one line, with the text around it: ``before ⟦old → new⟧ after``."""
    old, new = " ".join(old.split()), " ".join(new.split())
    start = len(os.path.commonprefix([old, new]))
    while start and old[start - 1].isalnum():  # whole words
        start -= 1
    end = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
    while end and old[len(old) - end].isalnum():
        end -= 1
    stop = len(old) - end
    middle = f"⟦{short(old[start:stop])} → {short(new[start : len(new) - end])}⟧"
    return f"{old[max(0, start - 50) : start]}{middle}{old[stop : stop + 30]}".strip()


def short(text: str) -> str:
    return text if len(text) <= 160 else f"{text[:100]} … {text[-50:]}"


def diffed(diff: str) -> str:
    """The changed lines of a unified diff, as ``changed`` writes them."""
    lines = [line for line in diff.splitlines() if not line.startswith(("---", "+++", "@@"))]
    old, new = (" ".join(line[1:] for line in lines if line.startswith(sign)) for sign in "-+")
    return changed(old, new)


# Python: mutmut


def python(jobs: int) -> list[Mutant]:
    tool = WORK / "mutmut"
    if not (tool / "bin" / "mutmut").exists():
        run("uv", "venv", "-q", "--clear", tool, "--python", "3.13")
        run("uv", "pip", "install", "-q", "--python", tool / "bin" / "python", *MUTMUT)
    # mutmut wants the package beside its config, and the tests look for the add-on in addon/.
    work = WORK / "python"
    shutil.rmtree(work, ignore_errors=True)
    (work / "tests").mkdir(parents=True)
    (work / "mutants").mkdir()
    (work / "snappy_audio_editor").symlink_to(ROOT / "addon" / "snappy_audio_editor")
    (work / "tests" / "unit").symlink_to(ROOT / "tests" / "unit")
    (work / "mutants" / "addon").symlink_to(".")
    (work / "mutants" / "ui").symlink_to(ROOT / "ui")  # a test compares a list with the page's
    shutil.copy(CONFIG / "mutmut.toml", work / "pyproject.toml")
    log = WORK / "python.log"
    print("+ mutmut run", f"(log: {log})", flush=True)
    with log.open("w") as out:
        args = [tool / "bin" / "mutmut", "run", "--max-children", str(jobs)]
        # GitHub's machines have UTC, which hides a wrong time zone. And each mutant leaves its tests' files behind:
        # where /tmp is memory, they once filled it.
        scratch = work / "tmp"
        scratch.mkdir()
        env = {**os.environ, "TZ": "Asia/Tokyo", "TMPDIR": str(scratch)}
        if subprocess.run(args, cwd=work, env=env, stdout=out, stderr=subprocess.STDOUT, check=False).returncode:
            raise SystemExit(log.read_text(encoding="utf-8")[-3000:])
    shutil.rmtree(scratch, ignore_errors=True)
    listing = "import json, sys; sys.path.insert(0, '.'); " + _LIST
    found = subprocess.run([tool / "bin" / "python", "-c", listing], cwd=work, stdout=subprocess.PIPE, check=True)
    return [Mutant(where, diffed(diff), status) for where, diff, status in json.loads(found.stdout)]


# Runs in mutmut's own Python: [function, diff, status] of each mutant; the diff only of a survivor.
_LIST = """
from mutmut.mutation.data import SourceFileMutationData
from mutmut.mutation.diff_apply import get_diff_for_mutant
from mutmut.stats import status_by_exit_code
from mutmut.utils.file_utils import walk_mutatable_files
from mutmut.utils.format_utils import orig_function_and_class_names_from_key
found = []
for path in walk_mutatable_files():
    data = SourceFileMutationData(path=path)
    data.load()
    for key, code in data.exit_code_by_key.items():
        status = status_by_exit_code[code]
        function, owner = orig_function_and_class_names_from_key(key)
        name = ".".join(part for part in (path.stem, owner, function.rpartition(".")[-1]) if part)
        lived = status not in ("killed", "timeout")
        found.append((name, get_diff_for_mutant(key, path=path) if lived else "", status))
json.dump(found, sys.stdout)
"""


# UI: Stryker


def lines_of(path: Path, functions: tuple[str, ...]) -> list[str]:
    """``first-last`` line ranges of the top-level ``functions`` in a file laid out by our formatter."""
    lines = path.read_text(encoding="utf-8").splitlines()
    ranges = []
    for name in functions:
        start = next(
            (i for i, line in enumerate(lines) if re.match(rf"(export )?(function|const) {name}\b", line)), None
        )
        if start is None:
            raise SystemExit(f"{path}: no function {name} (scripts/mutants.py lists it)")
        end = start
        if not lines[start].endswith(";"):
            end = next(i for i in range(start, len(lines)) if lines[i] in ("}", "};"))
        ranges.append(f"{start + 1}-{end + 1}")
    return ranges


def ui(jobs: int) -> list[Mutant]:
    tool = WORK / "stryker"
    modules = ROOT / "ui" / "node_modules"
    if not (tool / "node_modules" / "@stryker-mutator").exists():
        shutil.rmtree(tool, ignore_errors=True)
        tool.mkdir(parents=True)
        (tool / "package.json").write_text('{"private":true,"type":"module"}')
        # Vitest stays the one of ui/: two copies of it can't share a run.
        flags = ("--no-audit", "--no-fund", "--legacy-peer-deps", "--save-exact")
        run(shutil.which("npm") or "npm", "install", *flags, *STRYKER, cwd=tool)
        (tool / "node_modules" / "vitest").symlink_to(modules / "vitest")
    # Stryker works in copies of ui/ in here; what lies beside ui/ or can't be copied is linked.
    work = WORK / "ui"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / "node_modules").symlink_to(modules)
    (work / "addon").symlink_to(ROOT / "addon")
    source = ROOT / "ui" / "src"
    config = json.loads((CONFIG / "stryker.config.json").read_text(encoding="utf-8"))
    config["mutate"] = [
        f"src/{file}{lines}"
        for file, functions in UI.items()
        for lines in ([f":{span}" for span in lines_of(source / file, functions)] if functions else [""])
    ]
    config["concurrency"] = jobs
    shutil.copy(CONFIG / "vitest.config.mjs", work)
    made = work / "stryker.config.json"
    made.write_text(json.dumps(config), encoding="utf-8")
    report = WORK / "ui.json"
    report.unlink(missing_ok=True)
    run("node", tool / "node_modules/@stryker-mutator/core/bin/stryker.js", "run", made, cwd=ROOT / "ui")
    found = []
    for name, file in json.loads(report.read_text(encoding="utf-8"))["files"].items():
        lines = file["source"].splitlines()
        for mutant in file["mutants"]:
            start, end = mutant["location"]["start"], mutant["location"]["end"]
            old = "\n".join(lines[start["line"] - 1 : end["line"]])
            head = lines[start["line"] - 1][: start["column"] - 1]
            tail = lines[end["line"] - 1][end["column"] - 1 :]
            change = changed(old, head + mutant.get("replacement", "") + tail)
            status = mutant["status"].lower()
            if status == "runtimeerror" and "outside of a test run" in mutant.get("statusReason", ""):
                status = "killed"  # the tests could not even load the file; any other error says nothing
            found.append(Mutant(name.removeprefix("src/"), change, status))
    return found


# Rust: cargo-mutants


def rust(jobs: int, packages: list[str]) -> list[Mutant]:
    engine = ROOT / "engine"
    tool = WORK / "cargo"
    if not (tool / "bin" / "cargo-mutants").exists():
        run(
            "cargo",
            "install",
            "-q",
            "--locked",
            "--root",
            tool,
            "cargo-mutants",
            "--version",
            CARGO_MUTANTS,
            cwd=engine,
        )
    out = WORK / "rust"
    shutil.rmtree(out, ignore_errors=True)
    scratch = WORK / "tmp"  # the copies of engine/, each with its own target folder
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    for folder in ("contracts", "engine", "tests"):  # the tests find these from the repository's root
        (scratch / folder).symlink_to(ROOT / folder)
    env = {**os.environ, "TMPDIR": str(scratch)}
    env.pop("CARGO_TARGET_DIR", None)
    # A changed loop may collect without end and fill the memory before its time is up: the test then fails at 2 GB.
    env["CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER"] = f"prlimit --data={2 << 30}"
    chosen = [flag for package in packages for flag in ("--package", package)]
    # The engine itself needs the libraries in third_party/build, which git ignores.
    chosen += [] if packages and "snappy-engine" not in packages else ["--gitignore=false"]
    limits = ("--jobs", str(jobs), "--jobserver-tasks", str(jobs))
    args = (*limits, "--output", out, "--no-shuffle", "--colors", "never", *chosen)
    # 2: some were missed, 3: some timed out; what that means is decided here.
    run(tool / "bin" / "cargo-mutants", "mutants", *args, cwd=engine, env=env, ok=(0, 2, 3))
    shutil.rmtree(scratch, ignore_errors=True)
    outcomes = json.loads((out / "mutants.out" / "outcomes.json").read_text(encoding="utf-8"))["outcomes"]
    found = []
    for outcome in outcomes:
        if outcome["scenario"] == "Baseline":
            continue
        mutant = outcome["scenario"]["Mutant"]
        diff = (out / "mutants.out" / outcome["diff_path"]).read_text(encoding="utf-8")
        diff = diff.replace(" /* ~ changed by cargo-mutants ~ */", "")
        function = (mutant.get("function") or {}).get("function_name", "")
        found.append(Mutant(f"{mutant['file']} {function}".strip(), diffed(diff), outcome["summary"]))
    return found


# What happened

KILLED = {"killed", "timeout", "caught by type check", "CaughtMutant", "Timeout"}
# A change that does not compile is no mutant.
NONE = {"compileerror", "ignored", "skipped", "Unviable"}


def judge(part: str, mutants: list[Mutant]) -> int:
    """Prints the score and every survivor that explained.toml does not explain; returns how many there are."""
    entries = tomllib.loads(EXPLAINED.read_text(encoding="utf-8")).get(part, [])
    exact = {(entry["where"], change) for entry in entries for change in entry.get("changes", [])}
    kinds = {(entry.get("where", ""), entry["like"]) for entry in entries if "like" in entry}
    mutants = [mutant for mutant in mutants if mutant.status not in NONE]
    lived = [mutant for mutant in mutants if mutant.status not in KILLED]
    used, open_ones = set(), []
    for mutant in lived:
        reason = (mutant.where, mutant.change)
        alike = {(at, like) for at, like in kinds if at in ("", mutant.where) and re.search(like, mutant.change)}
        fits = {reason} & exact or alike
        used |= fits
        if not fits:
            open_ones.append(mutant)
    stale = (exact | kinds) - used
    for mutant in open_ones:
        print(f"SURVIVED ({mutant.status}) {mutant.where}\n  {mutant.change}")
    for where, change in sorted(stale):
        print(f"note: explained, but no survivor any more: {where}: {change}")
    counts = Counter(mutant.status for mutant in mutants)
    print(
        f"{part}: {len(mutants)} mutants, {len(mutants) - len(lived)} killed, {len(lived) - len(open_ones)} explained,"
        f" {len(open_ones)} unexplained ({dict(counts)})",
        flush=True,
    )
    (WORK / f"{part}-open.json").write_text(json.dumps(open_ones, indent=1, ensure_ascii=False), encoding="utf-8")
    return len(open_ones)


def main(parts: list[str], jobs: int, packages: list[str]) -> None:
    WORK.mkdir(exist_ok=True)
    left = 0
    for part in parts:
        mutants = python(jobs) if part == "python" else ui(jobs) if part == "ui" else rust(jobs, packages)
        left += judge(part, mutants)
    if left:
        raise SystemExit(f"{left} surviving mutants need a test, or a reason in {EXPLAINED.relative_to(ROOT)}")
