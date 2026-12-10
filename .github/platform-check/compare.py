"""Compare the results of the changed code with those of the original code.

Usage: python compare.py RESULTS_ROOT
RESULTS_ROOT holds one directory per job, named <what>--original and <what>--changed.
Exits with 1 if a test fails with the changed code that passes with the original code.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def load(directory: Path) -> dict[str, str]:
    """Return test id -> passed, failed or skipped."""
    tests: dict[str, str] = {}
    for path in sorted(directory.rglob("*.xml")):
        for case in ET.parse(path).getroot().iter("testcase"):
            kinds = {child.tag for child in case}
            state = "failed" if kinds & {"failure", "error"} else "skipped" if "skipped" in kinds else "passed"
            key = f"{case.get('classname')}::{case.get('name')}"
            if tests.get(key) != "failed":
                tests[key] = state
    for path in sorted(directory.rglob("*.no-result")):
        tests[f"{path.stem}::(no result, exit {path.read_text(encoding='utf-8')})"] = "failed"
    return tests


def main() -> int:
    root = Path(sys.argv[1])
    broken = False
    print("| Job | Original: passed / failed | Changed: passed / failed | Newly failing | Fixed |")
    print("|---|---|---|---|---|")
    details = []
    for changed_dir in sorted(root.glob("*--changed")):
        what = changed_dir.name.removesuffix("--changed")
        original = load(root / f"{what}--original")
        changed = load(changed_dir)
        new = sorted(key for key, state in changed.items() if state == "failed" and original.get(key) != "failed")
        fixed = sorted(key for key, state in original.items() if state == "failed" and changed.get(key) == "passed")
        counts = [
            f"{sum(s == 'passed' for s in tests.values())} / {sum(s == 'failed' for s in tests.values())}"
            for tests in (original, changed)
        ]
        print(f"| {what} | {counts[0]} | {counts[1]} | {len(new)} | {len(fixed)} |")
        details += [f"- {what}: newly failing `{key}` (original: {original.get(key, 'not there')})" for key in new]
        broken = broken or bool(new) or not changed or not original
    print()
    print("\n".join(details))
    return int(broken)


if __name__ == "__main__":
    raise SystemExit(main())
