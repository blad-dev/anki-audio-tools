"""One operation on the audio of many notes (F-BAT): what is asked, what it does to a note, and the run over all of
them. No window here, and nothing for the main thread: everything waits for the engine or the collection.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from html import escape, unescape
from os.path import isfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from .contracts import BATCH_OPERATION_VALUES
from .errors import (
    AQE_AUDIO_PROCESSING_FAILED,
    AQE_BATCH_INVALID_REQUEST,
    AQE_GRAPH_ANALYSIS_FAILED,
    AQE_MEDIA_REFERENCED_AUDIO_MISSING,
    AudioEditorError,
    coded,
)
from .jobs import discard, job, with_parameters
from .l10n import tr
from .operations import already_in_format, format_label, make_visualization_stem
from .presets import Preset, preset_by_id, run_steps
from .sound_refs import SoundReference, replace_sound_reference, safe_media_basename, select_first_sound_reference
from .toolbar import graph_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from .contracts import GraphSettings

    PutImage = Callable[[str, str], str]  # a field's content and an image file: its content with the image

logger = logging.getLogger(__name__)
UNDO_LABEL = "Snappy Audio Editor batch operation"
CANCELED = tr("Canceled before starting the next note.")
WARN = "batch_warn_before_replacing"
EXAMPLE_LENGTH = 60
_IMAGE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))[^>]*>""", re.IGNORECASE)
_LAYOUT = re.compile(r"(?i)</?(?:a|b|br|code|div|em|font|h[1-6]|i|li|ol|p|pre|s|span|strong|sub|sup|u|ul)\b[^>]*>")
_LINE = re.compile(r"(?i)</?(?:br|div|h[1-6]|li|ol|p|pre|ul)\b[^>]*>")


class Request(NamedTuple):
    operation: str
    source_field: str
    target_field: str | None = None  # where graph puts the image
    parameters: dict[str, Any] = {}  # noqa: RUF012 (never changed)
    preset: Preset | None = None
    audio_target_field: str | None = None
    graph_target_field: str | None = None


class Tools(NamedTuple):
    """What the work needs from outside."""

    config: dict[str, Any]
    media_dir: Path
    output_dir: Path
    artifact_dir: Callable[[str], Path]
    call: Callable[[str, dict[str, Any]], dict[str, Any]]  # an engine method; waits for its reply
    add_media: Callable[[Path], str]  # copies a file into the collection's media, and says its name there


class Result(NamedTuple):
    """What became of one note; ``fields`` holds each changed field's (old, new) content."""

    note_id: int
    status: str  # written, skipped or failed
    message: str
    audio: str = ""
    fields: dict[str, tuple[str, str]] = {}  # noqa: RUF012 (never changed)


class EngineError(Exception):
    """The engine could not do it."""

    def __init__(self, error: Mapping[str, Any]) -> None:
        super().__init__(str(error.get("message") or COMMAND_FAILED))
        self.unchanged = bool((error.get("detail") or {}).get("unchanged"))


COMMAND_FAILED = tr("Audio processing failed.")


def read_request(command: Mapping[str, Any], config: dict[str, Any]) -> Request:
    """The dialog's request. ValueError says what is still to choose."""
    operation = command.get("operation")
    if operation not in BATCH_OPERATION_VALUES:
        raise ValueError(f"Unsupported batch operation: {operation}")

    def field(name: str) -> str | None:
        value = command.get(name)
        return value if isinstance(value, str) and value else None

    source = field("source_field")
    if source is None:
        raise ValueError("Choose a source field before starting.")
    if operation == "preset":
        if field("preset_id") is None:
            raise ValueError("Choose a preset before starting.")
        try:
            preset = preset_by_id(config, command["preset_id"])
        except ValueError:
            raise ValueError("Selected preset is unavailable.") from None
        audio, graph = field("audio_target_field"), field("graph_target_field")
        if preset.steps and audio is None:
            raise ValueError("Choose an audio target field before starting.")
        if preset.graph is not None and graph is None:
            raise ValueError("Choose a graph target field before starting.")
        return Request("preset", source, preset=preset, audio_target_field=audio, graph_target_field=graph)
    target = field("target_field")
    if operation == "graph" and target is None:
        raise ValueError("Choose a target field before starting.")
    parameters = command.get("parameters")
    return Request(
        str(operation),
        source,
        target if operation == "graph" else None,
        parameters if isinstance(parameters, dict) else {},
    )


def append_image(html: str, name: str) -> str:
    """The image on a new line of the field."""
    image = f'<img src="{escape(name)}">'
    return f"{html}<br>{image}" if html else image


def process_note(
    note_id: int, fields: Mapping[str, str], request: Request, tools: Tools, put_image: PutImage = append_image
) -> Result:
    """Make the note's new files and say what its fields become; the note itself is not touched."""
    if request.source_field not in fields:
        return Result(note_id, "skipped", f"missing source field {request.source_field!r}")
    html = fields[request.source_field]
    try:
        reference = select_first_sound_reference(html).selected
    except AudioEditorError as error:
        return Result(note_id, "skipped", str(error))
    if reference is None:
        return Result(note_id, "skipped", f"source field {request.source_field!r} has no supported sound reference")
    audio = safe_media_basename(reference.filename)
    if request.operation == "graph" and request.target_field not in fields:
        return Result(note_id, "skipped", f"missing target field {request.target_field!r}", audio)
    source = tools.media_dir / audio
    if not isfile(source):  # Path.is_file() raises for a name that is too long
        missing = coded(AQE_MEDIA_REFERENCED_AUDIO_MISSING, f"media file not found: {audio}")
        return Result(note_id, "failed", missing, audio)
    if request.preset is not None:
        run, code = _preset, AQE_AUDIO_PROCESSING_FAILED if request.preset.steps else AQE_GRAPH_ANALYSIS_FAILED
    elif request.operation == "graph":
        run, code = _graph, AQE_GRAPH_ANALYSIS_FAILED
    else:
        run, code = _transform, AQE_AUDIO_PROCESSING_FAILED
    try:
        status, message, changed = run(fields, reference, source, request, tools, put_image)
    except Exception as error:
        if isinstance(error, EngineError) and error.unchanged and request.preset is None:
            return Result(note_id, "skipped", str(error), audio)
        return Result(note_id, "failed", coded(code, str(error) or COMMAND_FAILED), audio)
    return Result(note_id, status, message, audio, changed)


Outcome = tuple[str, str, dict[str, tuple[str, str]]]


def _graph(
    fields: Mapping[str, str], _: SoundReference, source: Path, request: Request, tools: Tools, put_image: PutImage
) -> Outcome:
    assert request.target_field is not None
    name = _take(_image(source, source.name, graph_settings(tools.config, None), tools), tools)
    old = fields[request.target_field]
    return "written", f"appended {name}", {request.target_field: (old, put_image(old, name))}


def _transform(
    fields: Mapping[str, str], reference: SoundReference, source: Path, request: Request, tools: Tools, _: PutImage
) -> Outcome:
    config = with_parameters(request.operation, tools.config, request.parameters)
    params = job(request.operation, config, source, tools.output_dir, tools.artifact_dir)
    if params is None:
        assert already_in_format(source.name, config["output_format"]) is not None
        return "skipped", f"already in {format_label(config['output_format'])} format", {}
    name = _take(_made(tools.call("render", params)), tools)
    old = fields[request.source_field]
    changed = {request.source_field: (old, replace_sound_reference(old, reference, name))}
    return "written", f"replaced audio with {name}", changed


def _preset(
    fields: Mapping[str, str],
    reference: SoundReference,
    source: Path,
    request: Request,
    tools: Tools,
    put_image: PutImage,
) -> Outcome:
    preset = request.preset
    assert preset is not None
    for wanted, target in ((preset.steps, request.audio_target_field), (preset.graph, request.graph_target_field)):
        if wanted and target not in fields:
            return "skipped", f"missing target field {target!r}", {}
    made: Path | None = None  # by the steps so far; each deletes the one before
    image: Path | None = None
    steps = run_steps(preset, tools.config, source, tools.output_dir, tools.artifact_dir)
    try:
        params = next(steps, None)
        while params is not None:
            made = _made(tools.call("render", params))
            try:
                params = steps.send(made)
            except StopIteration:
                params = None
        if preset.graph is not None:
            image = _image(made or source, (made or source).name, preset.graph, tools)
        changed: dict[str, tuple[str, str]] = {}
        if made is not None and request.audio_target_field is not None:
            # The target gets the source field's content with the new file, whatever it held (F-BAT-04).
            new = replace_sound_reference(fields[request.source_field], reference, tools.add_media(made))
            changed[request.audio_target_field] = (fields[request.audio_target_field], new)
        if image is not None and request.graph_target_field is not None:
            old = fields[request.graph_target_field]
            before = changed.get(request.graph_target_field, (old, old))[1]
            changed[request.graph_target_field] = (old, put_image(before, tools.add_media(image)))
    finally:
        steps.close()
        for path in (made, image):
            if path is not None:
                discard(path)
    if not changed:
        return "skipped", "nothing to change", {}
    return "written", f"ran preset {preset.name}", changed


def _image(source: Path, name: str, settings: GraphSettings, tools: Tools) -> Path:
    params = {
        "path": str(source),
        "settings": settings,
        "output_dir": str(tools.output_dir),
        "output_stem": make_visualization_stem(name, datetime.now()),
    }
    return _made(tools.call("svg", params))


def _made(reply: Mapping[str, Any]) -> Path:
    if "ok" not in reply:
        raise EngineError(reply.get("error") or {})
    return Path(reply["ok"]["output"])


def _take(output: Path, tools: Tools) -> str:
    try:
        return tools.add_media(output)
    finally:
        discard(output)


class Report:
    def __init__(self, total: int) -> None:
        self.total = total
        self.processed = self.written = self.skipped = self.failures = 0
        self.canceled = False
        self.audio = ""  # the last file worked on
        self.changes: Any = None  # what Anki shows anew

    @property
    def progress(self) -> str:
        audio = self.audio or tr("no audio")
        return tr(
            "Processed {0}/{1} notes. Current audio: {2}. Failures: {3}.",
            self.processed,
            self.total,
            audio,
            self.failures,
        )

    @property
    def summary(self) -> str:
        counts = (self.processed, self.total, self.written, self.skipped, self.failures)
        if self.canceled:
            return tr("Canceled: {0}/{1} notes processed, {2} written, {3} skipped, {4} failures.", *counts)
        return tr("Completed: {0}/{1} notes processed, {2} written, {3} skipped, {4} failures.", *counts)


def in_order[T, R](
    items: Iterable[T], work: Callable[[T], R], workers: int, canceled: Callable[[], bool]
) -> Iterator[tuple[T, R]]:
    """Each item with what ``work`` made of it, in order; ``workers`` of them are worked on at once, in threads.
    ``canceled`` is asked before each one is started."""
    waiting = deque(items)
    underway: deque[tuple[T, Future[R]]] = deque()
    with ThreadPoolExecutor(workers, thread_name_prefix="snappy-batch") as pool:
        while True:
            while waiting and len(underway) < workers and not canceled():
                underway.append((waiting[0], pool.submit(work, waiting.popleft())))
            if not underway:
                return
            item, made = underway.popleft()
            yield item, made.result()


def run(
    col: Any,
    note_ids: Sequence[int],
    request: Request,
    tools: Tools,
    canceled: Callable[[], bool],
    on_log: Callable[[str, Report], None],
    *,
    workers: int = 1,
) -> Report:
    """Work through the notes and write each one as it is done, in order (``in_order``).
    The run is one undo entry."""
    report = Report(len(note_ids))
    on_log(_start_line(len(note_ids), request), report)
    undo = _UndoEntry(col)
    for _, result in in_order(note_ids, lambda note_id: _process(col, note_id, request, tools), workers, canceled):
        if result.status == "written":
            result, changes = _write(col, result, undo)
            report.changes = changes or report.changes
        report.processed += 1
        report.written += result.status == "written"
        report.skipped += result.status == "skipped"
        report.failures += result.status == "failed"
        report.audio = result.audio or report.audio
        on_log(_result_line(result), report)
    if report.processed < report.total:
        report.canceled = True
        on_log(CANCELED, report)
    return report


def _process(col: Any, note_id: int, request: Request, tools: Tools) -> Result:
    try:
        fields = dict(col.get_note(note_id).items())
    except Exception as error:
        return Result(note_id, "failed", coded(AQE_BATCH_INVALID_REQUEST, str(error) or "note load failed"))
    return process_note(note_id, fields, request, tools)


class Replaced(NamedTuple):
    """What a run would replace: a field's content in some of the notes, and one of them as an example."""

    field: str
    notes: int
    example: str


def replaced_content(
    col: Any, note_ids: Sequence[int], request: Request, tools: Tools, canceled: Callable[[], bool]
) -> Replaced | None:
    """None when no note loses anything: a preset's audio takes the place of all that its target field holds
    (F-BAT-04), everything else exchanges the sound or adds to the field."""
    target = request.audio_target_field
    if request.preset is None or not request.preset.steps or target is None or target == request.source_field:
        return None
    notes, example = 0, ""
    for note_id in note_ids:
        if canceled():
            return None
        try:
            fields = dict(col.get_note(note_id).items())
        except Exception:  # the run says what is wrong with it
            continue
        old = fields.get(target, "")
        shown = _shown(old)
        if shown and old != fields.get(request.source_field) and _has_audio(fields, request, tools):
            notes, example = notes + 1, example or shown
    return Replaced(target, notes, example) if notes else None


def _has_audio(fields: Mapping[str, str], request: Request, tools: Tools) -> bool:
    try:
        reference = select_first_sound_reference(fields.get(request.source_field, "")).selected
    except AudioEditorError:
        return False
    return reference is not None and isfile(tools.media_dir / safe_media_basename(reference.filename))


def _shown(content: str) -> str:
    """A field's content on one line, as the user knows it from the editor; empty when they see nothing there."""
    named = _IMAGE.sub(lambda image: f" {image[1] or image[2] or image[3] or image[0]} ", content)
    text = " ".join(unescape(_LAYOUT.sub("", _LINE.sub(" ", named))).split())
    return text if len(text) <= EXAMPLE_LENGTH else text[: EXAMPLE_LENGTH - 1] + "…"


class _UndoEntry:
    """The run as one step for Undo, as long as nobody else changes the collection meanwhile, such as another add-on:
    what came after the entry would be merged into it, and undone with the run. Then the run goes on with a new one."""

    def __init__(self, col: Any) -> None:
        self._col = col
        self._step = 0

    def begin(self) -> None:
        if not self._step or self._col.undo_status().last_step != self._step:
            self._step = self._col.add_custom_undo_entry(UNDO_LABEL)

    def end(self) -> Any | None:
        """After every note: Anki keeps 30 steps, and the entry must still be one of them."""
        if self._col.undo_status().last_step == self._step + 1:
            try:
                return self._col.merge_undo_entries(self._step)
            except Exception as error:  # a change of the database outside Anki's own ways clears all steps
                logger.info("the note is a step of its own for Undo: %s", error)
        self._step = 0
        return None


def _write(col: Any, result: Result, undo: _UndoEntry) -> tuple[Result, Any | None]:
    """Put the new content into the note, unless one of its fields has changed since (F-BAT-05)."""
    try:
        note = col.get_note(result.note_id)
        for name, (old, _new) in result.fields.items():
            if note[name] != old:
                raise ValueError(f"target field {name!r} changed during batch processing")
        undo.begin()
        for name, (_old, new) in result.fields.items():
            note[name] = new
        changes = col.update_note(note)
    except Exception as error:
        message = str(error) or f"failed to update target field {next(iter(result.fields))!r}"
        return result._replace(status="failed", message=coded(AQE_BATCH_INVALID_REQUEST, message)), None
    return result, undo.end() or changes


def _result_line(result: Result) -> str:
    prefix = {"written": tr("WROTE"), "skipped": tr("SKIP"), "failed": tr("FAIL")}[result.status]
    audio = f" ({result.audio})" if result.audio else ""
    return tr("{0} note {1}{2}: {3}", prefix, result.note_id, audio, result.message)


def _start_line(total: int, request: Request) -> str:
    shown = {
        "slower": ("speed_step",),
        "faster": ("speed_step",),
        "volume_down": ("volume_step_db",),
        "volume_up": ("volume_step_db",),
        "remove_pauses": ("pause_aggressiveness", "pause_detection_algorithm"),
    }.get(request.operation, ())
    values = [f"{key}={request.parameters[key]}" for key in shown if key in request.parameters]
    if request.preset is not None:
        values = [f"preset={request.preset.name!r}"]
        targets = {"audio_target_field": request.audio_target_field, "graph_target_field": request.graph_target_field}
        values += [f"{key}={name!r}" for key, name in targets.items() if name is not None]
    return tr(
        "Starting batch: {0} notes, operation={1}, source={2}, target={3}, parameters={4}.",
        total,
        repr(request.operation),
        repr(request.source_field),
        repr(request.target_field),
        ", ".join(values) or tr("defaults"),
    )
