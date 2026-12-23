"""Export: the selected notes' audio files as a zip or as one MP3; the notes are only read (F-EXP)."""

from __future__ import annotations

import re
import tempfile
import zipfile
from os.path import isfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from .batch import EngineError, in_order
from .jobs import discard
from .l10n import tr
from .sound_refs import safe_media_basename, supported_sound_references

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from .contracts import FieldGroup

EXTENSIONS = {"zip": ".zip", "combined_mp3": ".mp3"}
MAX_SILENCE_SECONDS = 10.0


class Note(NamedTuple):
    id: int
    type_name: str
    fields: dict[str, str]


class Request(NamedTuple):
    mode: str
    destination: Path
    fields: dict[str, list[str]]  # by note type
    silence_seconds: float = 1.0
    normalize: bool = False


class Item(NamedTuple):
    """One file to export; ``place`` counts the field's files."""

    sequence: int
    note_id: int
    field: str
    place: int
    path: Path


def read_notes(col: Any, note_ids: Sequence[int]) -> Iterator[Note]:
    """The notes, in the order of ``note_ids``."""
    ids = ",".join(str(int(note_id)) for note_id in note_ids)
    rows = {row[0]: row[1:] for row in col.db.all(f"select id, mid, flds from notes where id in ({ids})")}
    types: dict[int, tuple[str, list[str]]] = {}
    for note_id in note_ids:
        if note_id not in rows:
            continue
        mid, contents = rows[note_id]
        if mid not in types:
            kind = col.models.get(mid)
            types[mid] = (kind["name"], [field["name"] for field in kind["flds"]])
        name, fields = types[mid]
        yield Note(note_id, name, dict(zip(fields, contents.split("\x1f"), strict=False)))


def fields_with_audio(notes: Iterable[Note]) -> list[FieldGroup]:
    """What is chosen at first (F-EXP-03)."""
    found: dict[str, dict[str, None]] = {}
    for note in notes:
        fields = found.setdefault(note.type_name, {})
        for name, html in note.fields.items():
            if name not in fields and "[sound:" in html and supported_sound_references(html):
                fields[name] = None
    return [{"name": name, "fields": list(fields)} for name, fields in found.items() if fields]


def read_request(command: Mapping[str, Any]) -> Request:
    """The dialog's request. ValueError says what is still to choose."""
    mode = command.get("mode")
    if mode not in EXTENSIONS:
        raise ValueError("Choose an export mode before starting.")
    destination = str(command.get("destination") or "").strip()
    if not destination:
        raise ValueError("Choose a destination before starting.")
    fields = {group["name"]: list(group["fields"]) for group in command.get("fields") or [] if group["fields"]}
    if not fields:
        raise ValueError("Choose at least one field before starting.")
    silence = float(command.get("silence_seconds", 1.0))
    if not 0 <= silence <= MAX_SILENCE_SECONDS:
        raise ValueError("Silence between clips must be between 0 and 10 seconds.")
    return Request(mode, Path(destination), fields, silence, bool(command.get("normalize")))


class Report:
    def __init__(self, destination: Path) -> None:
        self.destination = destination
        self.total = self.exported = self.skipped = self.failures = 0
        self.canceled = False
        self.audio = ""  # the last file worked on

    @property
    def progress(self) -> str:
        audio = self.audio or tr("No audio")
        return tr(
            "Exported {0}/{1} audio files. Current audio: {2}. Failures: {3}.",
            self.exported,
            self.total,
            audio,
            self.failures,
        )

    @property
    def summary(self) -> str:
        counts = tr("Exported: {0}. Skipped: {1}. Failures: {2}.", self.exported, self.skipped, self.failures)
        if self.failures:
            counts += " " + tr("Warning: not every file could be exported; the log says which.")
        if self.canceled:
            return tr("Audio export canceled after {0}/{1} audio files.", self.exported, self.total) + f" {counts}"
        output = " " + tr("Output: {0}.", self.destination) if self.exported else ""
        return tr("Audio export completed.") + f" {counts}{output}"


def plan(notes: Iterable[Note], request: Request, media_dir: Path, report: Report) -> tuple[list[Item], list[str]]:
    """Every supported file of the chosen fields, each file once (F-EXP-04), and what is said about the others."""
    items: list[Item] = []
    skipped: list[str] = []
    missing: list[str] = []
    seen: set[Path] = set()
    for note in notes:
        for field in request.fields.get(note.type_name, ()):
            about = f"note {note.id}, field {field!r}:"
            references = supported_sound_references(note.fields.get(field, ""))
            if field not in note.fields:
                skipped.append(f"Skipped {about} missing selected field {field!r}")
            elif not references:
                skipped.append(f"Skipped {about} field {field!r} has no supported sound reference")
            for index, reference in enumerate(references, start=1):
                name = safe_media_basename(reference.filename)
                path = media_dir / name
                if not name or not isfile(path):  # is_file() raises for a name that is too long
                    missing.append(f"Failed {about} media file not found: {name}")
                elif path.resolve() not in seen:
                    seen.add(path.resolve())
                    items.append(Item(len(items) + 1, note.id, field, index, path))
    report.total, report.skipped, report.failures = len(items), len(skipped), len(missing)
    return items, skipped + missing


def entry_name(item: Item, extension: str) -> str:
    """The file's name in the zip (F-EXP-01)."""
    field, stem = _safe(item.field) or "field", _safe(item.path.stem) or "field"
    return f"{item.sequence:04d}__note-{item.note_id}__{field}__{item.place:03d}__{stem}{extension}"


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip()).strip("._")


class CanceledError(Exception):
    """The user stopped the export."""


class _Run:
    def __init__(
        self,
        request: Request,
        report: Report,
        call: Callable[[str, dict[str, Any]], Mapping[str, Any]],
        canceled: Callable[[], bool],
        on_log: Callable[[str, Report], None],
        workers: int,
    ) -> None:
        self.request, self.report, self.on_log, self.workers = request, report, on_log, workers
        self.canceled = canceled
        self._call = call

    def check(self) -> None:
        if self.canceled():
            raise CanceledError

    def make(self, what: str, output: Path, **params: Any) -> Path:
        reply = self._call("export", {"make": what, "output": str(output), **params})
        self.check()  # the engine's answer to a cancel is an error too
        if "ok" not in reply:
            raise EngineError(reply.get("error") or {})
        return output

    def files(self, items: list[Item], make: Callable[[Item], Path], done: Callable[[Item], str]) -> Iterator[Path]:
        """What ``make`` gives for each item. One it cannot make is a failure, and the others are exported all the
        same (owner, 2026-12-22; the original stopped)."""

        def made(item: Item) -> Path | Exception:
            try:
                return make(item)
            except (EngineError, OSError) as error:
                return error

        for item, path in in_order(items, made, self.workers, self.canceled):
            self.report.audio = item.path.name
            if isinstance(path, Exception):
                self.report.failures += 1
                about = f"note {item.note_id}, field {item.field!r}"
                self.on_log(f"Failed {about}: could not export {item.path.name}: {path}", self.report)
            else:
                yield path
                self.report.exported += 1
                self.on_log(done(item), self.report)
        self.check()

    def zip(self, items: list[Item], work: Path, output: Path) -> None:
        normalize = self.request.normalize

        def name(item: Item) -> str:
            return entry_name(item, ".mp3" if normalize else item.path.suffix.lower())

        def make(item: Item) -> Path:
            if normalize:
                return self.make("entry", work / name(item), source=str(item.path))
            with item.path.open("rb"):  # it can be read
                return item.path

        def done(item: Item) -> str:
            return f"{'Normalized and exported' if normalize else 'Exported'} {item.path.name} as {name(item)}."

        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
            names = {item.path: name(item) for item in items}
            for path in self.files(items, make, done):
                archive.write(path, arcname=names.get(path, path.name))
                if normalize:
                    discard(path)

    def combined_mp3(self, items: list[Item], work: Path, output: Path) -> None:
        normalize = self.request.normalize

        def make(item: Item) -> Path:
            clip = work / f"{item.sequence:05d}.wav"
            return self.make("clip", clip, source=str(item.path), normalize=normalize)

        def done(item: Item) -> str:
            return f"{'Normalized' if normalize else 'Prepared'} {item.path.name} for combined MP3 export."

        clips = [str(clip) for clip in self.files(items, make, done)]
        if clips:
            self.make("join", output, clips=clips, silence_seconds=self.request.silence_seconds)


def run(
    notes: Iterable[Note],
    request: Request,
    media_dir: Path,
    call: Callable[[str, dict[str, Any]], Mapping[str, Any]],
    canceled: Callable[[], bool],
    on_log: Callable[[str, Report], None],
    *,
    workers: int = 1,
) -> Report:
    """Write the destination, whole or not at all: what is under way stands in a folder beside it."""
    report = Report(request.destination)
    on_log(tr("Starting audio export."), report)
    items, notices = plan(notes, request, media_dir, report)
    for notice in notices:
        on_log(notice, report)
    if not items:
        return report
    folder = request.destination.parent
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".snappy_export_", dir=folder, ignore_cleanup_errors=True) as name:
        work = Path(name)
        output = work / f"export{EXTENSIONS[request.mode]}"
        export = _Run(request, report, call, canceled, on_log, workers)
        try:
            (export.zip if request.mode == "zip" else export.combined_mp3)(items, work, output)
        except CanceledError:
            report.canceled = True
            return report
        if report.exported:
            output.replace(request.destination)
    return report
