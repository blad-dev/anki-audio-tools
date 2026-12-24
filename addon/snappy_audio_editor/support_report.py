"""The support report: what a developer needs to see after a problem, as a text file (F-RUN-03)."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .diagnostics import Diagnostics, Event

FOLDER = "support_reports"
LOG_TAIL_LINES = 200
CRASH_TAIL_LINES = 100
EVENT_COUNT = 40
FAILURES = {
    "denoise": "Latest denoise failure",
    "voice_only": "Latest Voice Only failure",
    "pauses": "Latest pause-shortening failure",
    "other": "Latest failure of another audio job",
}


def report_text(
    diagnostics: Diagnostics, *, about: Mapping[str, str], engine: Any, crash_log: Path, profile: str = ""
) -> str:
    """``about`` says what is installed and ``engine`` how its health is; ``crash_log`` is Anki's."""
    lines = ["Snappy Audio Editor Support Report", f"Generated: {datetime.now(UTC).isoformat(timespec='seconds')}"]
    lines += [f"{name}: {value or 'n/a'}" for name, value in about.items()]
    sections: list[tuple[str, Iterable[str]]] = [("Audio engine", [json.dumps(engine, indent=2, ensure_ascii=False)])]
    sections += [(title, _failure(diagnostics.failures.get(kind))) for kind, title in FAILURES.items()]
    error = diagnostics.latest_error
    sections += [
        ("Latest error", [_line(error)] if error else ["None in this session."]),
        ("Recent events", [_line(event) for event in list(diagnostics.recent)[-EVENT_COUNT:]]),
        ("Crash data", _crash_data(diagnostics, crash_log)),
        (f"Log (last {LOG_TAIL_LINES} lines)", [tail(diagnostics.log_path, LOG_TAIL_LINES)]),
    ]
    for title, content in sections:
        lines += ["", title, *content]
    return without_user_name("\n".join(lines) + "\n", Path.home(), profile)


def without_user_name(text: str, home: PurePath, profile: str = "") -> str:
    """The home folder as ``~``, the user's name in other paths as ``<user>`` and the folder of Anki's ``profile``,
    which many call by their name, as ``<profile>`` (SPEC C37): people post reports."""
    if len(home.parts) < 2:  # a system's service: "/"
        return text
    slash = r"(?:\\\\|\\|/)"  # JSON doubles a backslash
    parts = [re.escape(part.strip("\\/")) for part in home.parts if part.strip("\\/")]
    end = r"(?![\w.-])"
    start = "" if home.drive else slash
    if profile:
        text = re.sub(f"({slash}){re.escape(profile)}(?={slash})", r"\1<profile>", text, flags=re.IGNORECASE)
    text = re.sub(start + slash.join(parts) + end, "~", text, flags=re.IGNORECASE)
    short = re.escape(re.sub(r"[ .]", "", home.parts[-1])[:6])  # C:\\Users\\JOHANN~1, which Windows makes of long names
    text = re.sub(rf"({slash}){short}~\d+{end}", r"\1<user>", text, flags=re.IGNORECASE)
    return re.sub(f"({slash}){parts[-1]}{end}", r"\1<user>", text, flags=re.IGNORECASE)


def write_report(folder: Path, text: str) -> Path:
    path = folder / FOLDER / f"support-report-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def tail(path: Path, lines: int) -> str:
    """The last ``lines`` of a file, or why there are none."""
    try:
        found = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return f"File not found: {path}"
    except OSError as error:
        return f"Could not read {path}: {error}"
    return "\n".join(found[-lines:]) or "(empty)"


def _failure(failure: Event | None) -> list[str]:
    if failure is None:
        return ["None in this session."]
    commands = [f"{number}. {command}" for number, command in enumerate(failure["commands"], start=1)]
    return [
        f"Time: {failure['time']}",
        f"Job: {failure['job']}",
        f"File: {failure['file']}",
        f"Message: {failure['message']}",
        "The same by hand:",
        *(commands or ["(it failed before the first command)"]),
    ]


def _crash_data(diagnostics: Diagnostics, crash_log: Path) -> list[str]:
    before = diagnostics.unfinished
    return [
        f"This session: {diagnostics.session}",
        f"Previous session ended cleanly: {'yes' if before is None else f'no, {json.dumps(before)}'}",
        f"Anki's crash log ({crash_log}):",
        tail(crash_log, CRASH_TAIL_LINES),
    ]


def _line(event: Event) -> str:
    return f"{event['time']} {event['level']} {event['source']}: {event['event']}"
