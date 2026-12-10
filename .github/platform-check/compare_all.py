"""Run all E2E tests with both versions on one machine, then repeat what failed with only one of them.

Usage: python compare_all.py ORIGINAL_REPO CHANGED_REPO RESULTS_DIR [REPEATS]
"""

import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from compare import load

HERE = Path(__file__).resolve().parent


def run(repo, out, files=()):
    subprocess.run([sys.executable, str(HERE / "run_e2e.py"), str(out), *files], cwd=repo, check=True)


def main() -> int:
    repos = {"original": Path(sys.argv[1]).resolve(), "changed": Path(sys.argv[2]).resolve()}
    results = Path(sys.argv[3]).resolve()
    repeats = int(sys.argv[4]) if len(sys.argv) > 4 else 5
    first = {}
    for code, repo in repos.items():
        run(repo, results / f"all--{code}")
        first[code] = load(results / f"all--{code}")
    differing = sorted(
        test for test in first["original"].keys() | first["changed"].keys()
        if (first["original"].get(test) == "failed") != (first["changed"].get(test) == "failed")
    )
    files = sorted({f"e2e/{test.split('::')[0].split('.')[-1]}.py" for test in differing})
    failed = {code: defaultdict(int) for code in repos}
    runs = {code: defaultdict(int) for code in repos}
    for number in range(repeats if files else 0):
        order = list(repos) if number % 2 == 0 else list(repos)[::-1]
        for code in order:
            here = [name for name in files if (repos[code] / name).is_file()]
            out = results / f"repeat-{number}--{code}"
            run(repos[code], out, here)
            for test, state in load(out).items():
                runs[code][test] += 1
                failed[code][test] += state == "failed"

    lines = ["| All tests | Original | Changed |", "|---|---|---|"]
    for state in ("passed", "failed", "skipped"):
        lines.append(f"| {state} | " + " | ".join(
            str(sum(value == state for value in first[code].values())) for code in repos) + " |")
    lines += ["", "| Failed with only one version, first run and repeats | Original | Changed |", "|---|---|---|"]
    for test in differing:
        cells = [
            f"{failed[code][test] + (first[code].get(test) == 'failed')} of {runs[code][test] + (test in first[code])}"
            for code in repos
        ]
        lines.append(f"| {test} | {cells[0]} | {cells[1]} |")
    (results / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
