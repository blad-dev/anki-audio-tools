"""The engine does not outlive Anki on Windows (SPEC §5.1)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

ADDON = Path(__file__).resolve().parents[2] / "addon"
# A parent that starts a child which reads no stdin, says its pid, and waits to be killed.
PARENT = f"""
import subprocess, sys, time
sys.path.insert(0, {str(ADDON)!r})
from snappy_audio_editor.windows_job import end_with_this_process
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
end_with_this_process(child)
print(child.pid, flush=True)
time.sleep(60)
"""


def runs(pid: int) -> bool:
    found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=True)
    return str(pid) in found.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows'")
def test_a_child_ends_when_its_parent_is_killed() -> None:
    parent = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
    assert parent.stdout is not None
    child = int(parent.stdout.readline())
    assert runs(child)
    parent.kill()
    deadline = time.monotonic() + 10
    while runs(child):
        assert time.monotonic() < deadline, "the child outlived its parent"
        time.sleep(0.1)
