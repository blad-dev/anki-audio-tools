"""Alternate between the original and the changed code on one machine.

Measures the editor and repeats the tests that failed for only one of the versions.

Usage: python run_focus.py ORIGINAL_REPO CHANGED_REPO RESULTS_DIR ROUNDS [MAX_MINUTES] [MEASUREMENT ...]
"""

import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEASUREMENTS = sys.argv[6:] or ["measure_editor", "measure_play"]
TESTS = {
    "test_editor_note_switch_workflow.py": "",
    "test_editor_playback_workflow.py": "cursor_drag or drag_to_70 or without_graph_shown",
}


def run_pytest(repo, name, results, label, extra_env=None, only=""):
    env = {**os.environ, "PYTHONPATH": str(HERE), **(extra_env or {})}
    xml = results / f"{label}.xml"
    command = [sys.executable, "-m", "pytest", f"e2e/{name}", "-p", "nodialog", "-q", "--tb=short",
               "--randomly-seed=1", f"--junitxml={xml}", *(["-k", only] if only else [])]
    with (results / f"{label}.log").open("wb") as log:
        try:
            subprocess.run(command, cwd=repo, env=env, stdout=log, stderr=log, timeout=420)
        except subprocess.TimeoutExpired:
            log.write(b"\nTIMEOUT\n")
    return xml


def main() -> int:
    repos = {"original": Path(sys.argv[1]).resolve(), "changed": Path(sys.argv[2]).resolve()}
    results = Path(sys.argv[3]).resolve()
    results.mkdir(parents=True, exist_ok=True)
    rounds = int(sys.argv[4])
    deadline = time.monotonic() + 60 * float(sys.argv[5] if len(sys.argv) > 5 else 60)
    measured = {code: defaultdict(list) for code in repos}
    tests = {code: defaultdict(list) for code in repos}
    for repo in repos.values():
        for measurement in MEASUREMENTS:
            shutil.copy(HERE / f"{measurement}.py", repo / "e2e" / f"test_zz_{measurement}.py")

    done = 0
    for number in range(rounds):
        # Swap the order every round, so that neither version always runs first.
        order = list(repos) if number % 2 == 0 else list(repos)[::-1]
        for measurement in MEASUREMENTS:
            for code in order:
                label = f"{measurement}-{code}-{number}"
                out = results / f"{label}.json"
                run_pytest(repos[code], f"test_zz_{measurement}.py", results, label, {"AQE_MEASURE_OUT": str(out)})
                if out.is_file():
                    for key, value in json.loads(out.read_text(encoding="utf-8")).items():
                        measured[code][key].extend(value if isinstance(value, list) else [value])
        for name, only in TESTS.items():
            for code in order:
                if not (repos[code] / "e2e" / name).is_file():
                    continue
                xml = run_pytest(repos[code], name, results, f"{Path(name).stem}-{code}-{number}", only=only)
                if not xml.is_file():
                    tests[code][f"{name} (no result)"].append(False)
                    continue
                for case in ET.parse(xml).getroot().iter("testcase"):
                    failed = case.find("failure") is not None or case.find("error") is not None
                    tests[code][f"{Path(name).stem}::{case.get('name')}"].append(not failed)
        done += 1
        print(f"round {done} finished", flush=True)
        if time.monotonic() > deadline:
            break

    lines = [f"{done} rounds, both versions alternating on the same machine", "",
             "| Median in ms (smallest to largest) | Original | Changed |", "|---|---|---|"]
    for key in {**measured["original"], **measured["changed"]}:
        cells = [
            f"{statistics.median(v):.0f} ({min(v):.0f} to {max(v):.0f})" if (v := measured[code].get(key)) else "no result"
            for code in repos
        ]
        lines.append(f"| {key} | {cells[0]} | {cells[1]} |")
    lines += ["", "| Share of the opened editors | Original | Changed |", "|---|---|---|"]
    for key, text, over in (
        ("without graph: longest pause of the page", "page blocked for more than 2 s", 2000),
        ("without graph: longest pause of Anki", "Anki blocked for more than 2 s", 2000),
        ("without graph: wait for the click", "wait for the click more than 4.5 s", 4500),
        ("without graph: wait for the click", "wait for the click more than 5 s (the test fails)", 5000),
        ("from 70%: times the test sees 'playing'", "'playing' never seen (the test fails)", None),
    ):
        cells = []
        for code in repos:
            values = measured[code].get(key, [])
            hits = [value == 0 if over is None else value > over for value in values]
            cells.append(f"{sum(hits)} of {len(hits)}")
        lines.append(f"| {text} | {cells[0]} | {cells[1]} |")
    lines += ["", "| Failed runs | Original | Changed |", "|---|---|---|"]
    for key in sorted({**tests["original"], **tests["changed"]}):
        runs = {code: tests[code].get(key, []) for code in repos}
        cells = [f"{values.count(False)} of {len(values)}" if values else "not there" for values in runs.values()]
        lines.append(f"| {key} | {cells[0]} | {cells[1]} |")
    (results / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
