"""Run every E2E file in its own Anki process, so that one crash or hang cannot hide the rest.

Usage: python run_e2e.py RESULTS_DIR [FILE ...]   (from the repository root)
"""

import os
import subprocess
import sys
import time
from pathlib import Path

TIMEOUT_S = 420


def main() -> int:
    results = Path(sys.argv[1]).resolve()
    results.mkdir(parents=True, exist_ok=True)
    files = sys.argv[2:] or sorted(path.as_posix() for path in Path("e2e").glob("test_*.py"))
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(Path(__file__).parent), env.get("PYTHONPATH")]))
    for index, name in enumerate(files, 1):
        stem = Path(name).stem
        command = [
            sys.executable, "-m", "pytest", name, "-p", "nodialog", "-q", "--tb=short",
            "--randomly-seed=1", f"--junitxml={results / (stem + '.xml')}",
        ]
        start = time.monotonic()
        with (results / f"{stem}.log").open("wb") as log:
            try:
                code = str(subprocess.run(command, env=env, stdout=log, stderr=log, timeout=TIMEOUT_S).returncode)
            except subprocess.TimeoutExpired:
                code = "timeout"
        if not (results / f"{stem}.xml").is_file():
            (results / f"{stem}.no-result").write_text(code, encoding="utf-8")
        print(f"[{index}/{len(files)}] {stem}: exit {code}, {time.monotonic() - start:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
