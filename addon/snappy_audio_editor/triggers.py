"""Triggers: rules that run an operation or a preset when a note is added or edited (F-TRG).

What each rule did to a note is kept in a file per collection, so that no audio is worked on twice.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections import deque
from datetime import UTC, datetime
from functools import partial
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from .batch import Request, process_note
from .contracts import BATCH_OPERATION_VALUES
from .errors import AudioEditorError
from .presets import Step, chosen_format, preset_by_id
from .sound_refs import select_first_sound_reference
from .toolbar import GRAPH_DEFAULTS, quick_value

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Iterable, Mapping

    from .batch import Result, Tools

KEY = "audio_trigger_rules"
FILES_KNOWN = 20  # of one field, for each rule
FOLDER = "trigger_state"
OPERATIONS = frozenset(BATCH_OPERATION_VALUES) - {"preset"}
FORMATS = frozenset({"convert", "reduce_size"})  # what they make is always in a format of their own
logger = logging.getLogger(__name__)


class Rule(NamedTuple):
    id: str
    event: str
    note_type: tuple[int | None, str]
    request: Request
    fingerprint: str  # what it does: a changed rule works on the same audio again


def read_rules(config: dict[str, Any]) -> list[Rule]:
    """The enabled rules. One that is none, or names a preset that is gone, is logged and left out."""
    rules: dict[str, Rule] = {}
    raw = config.get(KEY)
    for item in raw if isinstance(raw, list) else []:
        try:
            if not isinstance(item, dict):
                raise ValueError("Trigger rule must be an object")
            if item.get("enabled") is True:
                rule = _rule(item, config)
                if rule.id in rules:
                    raise ValueError(f"Duplicate trigger rule ID: {rule.id}")
                rules[rule.id] = rule
        except ValueError as error:
            logger.warning("a trigger rule is not used: %s", error)
    return list(rules.values())


def check_rules(config: dict[str, Any]) -> None:
    """ValueError, with what is wrong, unless every rule can run, the disabled ones too (F-SET-04)."""
    seen: set[str] = set()
    for item in config[KEY]:
        if not isinstance(item, dict):
            raise ValueError("Trigger rule must be an object")
        _text(item.get("name"), "Trigger name")
        rule = _rule(item, config)
        if rule.id in seen:
            raise ValueError(f"Duplicate trigger rule ID: {rule.id}")
        seen.add(rule.id)


def _rule(raw: dict[str, Any], config: dict[str, Any]) -> Rule:
    event, action = raw.get("event"), raw.get("action_type")
    if event not in ("add", "edit"):
        raise ValueError(f"Invalid trigger event: {event}")
    note_type, parameters = raw.get("note_type"), raw.get("parameters") or {}
    if not isinstance(note_type, dict) or not isinstance(parameters, dict):
        raise ValueError("Trigger note type and parameters must be objects")
    type_id = note_type.get("id")
    source, target = _text(raw.get("source_field"), "Trigger source field"), raw.get("target_field") or None
    does: list[Any] = [action, target]
    if action == "operation":
        operation = raw.get("operation")
        if operation not in OPERATIONS:
            raise ValueError(f"Unsupported trigger operation: {operation}")
        wants_target = operation == "graph"
        request = Request(str(operation), source, target, parameters)
        does += [operation, parameters]
    elif action == "preset":
        preset = preset_by_id(config, raw.get("preset_id"))
        wants_target = preset.graph is not None
        request = Request("preset", source, None, {}, preset, source if preset.steps else None, target)
        does += [preset.steps, preset.graph]
    else:
        raise ValueError(f"Invalid trigger action type: {action}")
    if wants_target != (target is not None):
        raise ValueError("A trigger rule needs a target field for its graph, and only for that")
    if target == source:  # the graph takes the place of all that its field holds
        raise ValueError("The graph of a trigger rule cannot replace its source field")
    return Rule(
        _text(raw.get("id"), "Trigger rule ID"),
        event,
        (type_id if type(type_id) is int else None, _text(note_type.get("name"), "Trigger note type name")),
        request,
        json.dumps(does, sort_keys=True, separators=(",", ":")),
    )


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a text")
    return value.strip()


def audio_of(html: str) -> str | None:
    """The file a rule would work on."""
    try:
        reference = select_first_sound_reference(html).selected
    except AudioEditorError:
        return None
    return None if reference is None else reference.filename


class Job(NamedTuple):
    note_id: int
    rule: Rule
    audio: str  # the source field's file when the note was saved
    tools: Tools
    by_toolbar: bool = False  # the user made ``audio`` with the toolbar
    chosen_over: str | None = None  # the format that the rules want, when the user chose the one of ``audio``

    @property
    def steps(self) -> tuple[Step, ...]:
        """What to do to the sound: nothing to one that the user made with the toolbar, and can undo (SPEC C49), and no
        other format for one whose format they chose (C55)."""
        if self.by_toolbar:
            return ()
        steps = _steps(self.rule.request)
        if self.chosen_over is None or chosen_format(steps, self.tools.config) is None:
            return steps
        return tuple(step for step in steps if step.operation not in FORMATS)

    @property
    def leaves(self) -> bool:
        """Whether there is nothing to do but remember the sound."""
        preset = self.rule.request.preset
        return _changes_its_sound(self.rule) and not self.steps and (preset is None or preset.graph is None)

    @property
    def key(self) -> str:
        """The original's, so that its state can be read."""
        return json.dumps([self.note_id, self.rule.id, self.rule.request.source_field], separators=(",", ":"))


def jobs_for(
    event: str,
    note: Any,
    config: dict[str, Any],
    tools: Callable[[], Tools],
    by_toolbar: Container[str] = (),
    keeps: Callable[[str, str], bool] = lambda _name, _wanted: False,
) -> list[Job]:
    """What the rules want done with a note that was added or edited. ``by_toolbar``: files the toolbar put into it;
    ``keeps``: whether the user chose a file's format over the one that the rules want."""
    if not config.get(KEY):
        return []
    kind = note.note_type() or {}
    jobs = []
    for rule in read_rules(config):
        if rule.event != event or not _is_for(rule, kind):
            continue
        field = rule.request.source_field
        audio = audio_of(note[field]) if field in note else None
        if audio is not None:
            wanted = wanted_format(note, field, audio, config, new=event == "add")
            over = wanted if wanted is not None and keeps(audio, wanted) else None
            jobs.append(Job(int(note.id), rule, audio, tools(), audio in by_toolbar, over))
    return jobs


def _steps(request: Request) -> tuple[Step, ...]:
    return request.preset.steps if request.preset else (Step(request.operation, dict(request.parameters)),)


def _is_for(rule: Rule, kind: Mapping[str, Any]) -> bool:
    type_id, type_name = rule.note_type
    return kind.get("id") == type_id if type_id is not None else kind.get("name") == type_name


def wanted_format(note: Any, field: str, name: str, config: dict[str, Any], *, new: bool = False) -> str | None:
    """The format that a rule converts the sound ``name`` of the note's ``field`` to: the toolbar writes it at once
    (SPEC C55). Of several rules the one that would run last counts. A ``new`` note, or one that is not added yet,
    first gets the rules for new notes."""
    if not config.get(KEY) or audio_of(note[field]) != name:
        return None
    kind = note.note_type() or {}
    rules = [rule for rule in read_rules(config) if rule.request.source_field == field and _is_for(rule, kind)]
    wanted = None
    for event in ("add", "edit") if new or not note.id else ("edit",):
        for rule in rules:
            if rule.event == event:
                wanted = chosen_format(_steps(rule.request), config) or wanted
    return wanted


class ChosenFormats:
    """Files in another format than a rule wants, because the user chose it with Convert. Each is kept with what the
    rule wanted then: once that changes, the rule decides again. A line for each file, so that adding one is quick."""

    KNOWN = 2000

    def __init__(self, folder: Path) -> None:
        self.path = folder / "chosen_formats.jsonl"
        self._wanted: dict[str, str] = {}
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                name, wanted = json.loads(line)
            except (TypeError, ValueError):
                continue  # cut off by a crash
            self._wanted[str(name)] = str(wanted)
        self._wanted = dict(list(self._wanted.items())[-self.KNOWN :])
        if len(lines) != len(self._wanted):
            self._write("w", self._wanted)

    def keeps(self, name: str, wanted: str) -> bool:
        return self._wanted.get(name) == wanted

    def add(self, name: str, wanted: str) -> None:
        self._wanted[name] = wanted
        self._write("a", {name: wanted})

    def _write(self, mode: str, files: dict[str, str]) -> None:
        try:
            self.path.parent.mkdir(exist_ok=True)
            with self.path.open(mode, encoding="utf-8") as file:
                file.writelines(json.dumps(each) + "\n" for each in files.items())
        except OSError as error:  # until Anki closes, it is known here
            logger.warning("a chosen format is not recorded: %s", error)


def _files(entry: dict[str, Any]) -> list[Any]:
    """The files that the entry's rule need not work on: what it was given, and what became of that."""
    files = entry.get("files")
    last = [entry.get("last_handled_field_filename")] if entry.get("status") == "succeeded" else []
    return [*(files if isinstance(files, list) else []), *last]


def _changes_its_sound(rule: Rule) -> bool:
    request = rule.request
    if request.operation == "preset":
        return request.audio_target_field == request.source_field
    return request.operation != "graph"


class State:
    """What the rules last did to the notes of one collection.

    Each job adds a line to a second file, whose lines the next start puts in place: writing them all for each job
    would take longer with every note.
    """

    def __init__(self, folder: Path, collection: str) -> None:
        digest = hashlib.sha256(collection.encode()).hexdigest()[:16]
        self.path = folder / FOLDER / f"{digest}.json"
        self.added = self.path.with_suffix(".jsonl")
        self.entries: dict[str, dict[str, Any]] = {}
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = None
        if isinstance(entries, dict):
            self.entries = {key: entry for key, entry in entries.items() if isinstance(entry, dict)}
        try:
            lines = self.added.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                key, entry = json.loads(line)
            except (TypeError, ValueError):
                continue  # cut off by a crash
            self.entries[key] = entry
        written = self.path.with_suffix(".tmp")
        try:
            written.write_text(json.dumps(self.entries, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(written, self.path)
            self.added.unlink()
        except OSError as error:  # held by another program: the next start puts the lines in place
            logger.warning("the triggers' record stays as it is: %s", error)

    def handled(self, job: Job) -> bool:
        entry = self.entries.get(job.key, {})
        return entry.get("action_fingerprint") == job.rule.fingerprint and job.audio in _files(entry)

    def only_drawn(self, job: Job) -> bool:
        """Whether the job's rule tried only its graph for this sound, which the toolbar had made, and failed."""
        entry = self.entries.get(job.key, {})
        return entry.get("action_fingerprint") == job.rule.fingerprint and entry.get("only_drawn") == job.audio

    def done(self, job: Job, handled: str | None, error: str | None, beside: Iterable[str] | None = None) -> None:
        """``handled``: the file now in the field, which the rule need not work on; None after a failure.
        ``beside``: if the rule changes the field's own sound, the keys of all rules that do."""
        old = self.entries.get(job.key, {})
        entry = self.entries[job.key] = {
            "status": "failed" if handled is None else "succeeded",
            "last_handled_field_filename": handled,
            "action_fingerprint": job.rule.fingerprint,
            "last_error": error,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        if handled is None and job.by_toolbar:
            entry["only_drawn"] = job.audio
        changed = [job.key]
        if beside is not None:
            # The field can get each of these files again: another rule goes on with it, or the user takes it back.
            files = _files(old) if old.get("action_fingerprint") == job.rule.fingerprint else []
            if handled is not None:
                others = [key for key in beside if key != job.key and job.audio in _files(self.entries.get(key, {}))]
                changed += others
                files += [name for key in others for name in _files(self.entries[key])] + [job.audio, handled]
            entry["files"] = list(dict.fromkeys(files))[-FILES_KNOWN:]
            for key in changed[1:]:
                self.entries[key] = {**self.entries[key], "files": entry["files"]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.added.open("a", encoding="utf-8") as added:
                added.writelines(json.dumps([key, self.entries[key]]) + "\n" for key in changed)
        except OSError as problem:  # the note has its change; until Anki closes, it is known here
            logger.warning("what a trigger did is not recorded: %s", problem)


class Triggers:
    """The jobs of one collection, worked through one after another, off the main thread."""

    def __init__(
        self,
        col: Any,
        folder: Path,
        start: Callable[[Callable[[], None]], None],
        alone: Callable[[Callable[[], Any]], Any] = lambda work: work(),
    ) -> None:
        """``start`` runs a function in a thread, where it may take its time; ``alone`` does it while nothing else uses
        the collection, and returns its result."""
        self._alone = alone
        self.col = col
        self._folder = folder
        self._start = start
        self._state: State | None = None
        self._queue: deque[Job] = deque()
        self._lock = threading.Lock()
        self._current: Job | None = None
        self._recording = threading.RLock()  # for the state, which the end of Anki uses on the main thread
        self._running = False
        self._stopped = False
        self._first: deque[Callable[[], None]] = deque()
        self.on_changes: Callable[[Any], None] = lambda _changes: None  # called from the thread
        # A file made of one whose format the user chose, in the same, and the format that the rules want instead.
        self.on_format_kept: Callable[[str, str], None] = lambda _name, _wanted: None  # called from the thread

    def add(self, jobs: list[Job]) -> None:
        with self._lock:
            self._queue.extend(jobs)
        self._go()

    def first(self, work: Callable[[], None]) -> None:
        """``work`` changes the file with what the rules have done. It comes before the next job, which reads that file
        anew; the jobs that wait stay."""

        def change() -> None:
            with self._recording:
                self._state = None
                work()

        with self._lock:
            self._first.append(change)
        self._go()

    def _go(self) -> None:
        with self._lock:
            starting = not self._running and bool(self._queue or self._first)
            self._running = self._running or starting
        if starting:
            self._start(self._work)

    def stop(self) -> None:
        """Anki is closing the collection. Only it knows which sounds the toolbar made, so that is recorded now."""
        with self._lock:
            self._stopped = True
            left = [job for job in (self._current, *self._queue) if job is not None and job.by_toolbar]
            self._queue.clear()
        for job in left:
            if _changes_its_sound(job.rule):
                self._record(job, job.audio if job.leaves else None, "Anki was closed", self._beside(job))

    def _record(self, job: Job, handled: str | None, error: str | None, beside: Iterable[str] | None) -> None:
        with self._recording:
            self._known().done(job, handled, None if handled is not None else error, beside)

    def _known(self) -> State:
        with self._recording:
            if self._state is None:
                self._state = State(self._folder, str(self.col.path))
            return self._state

    def obsolete(self, job: Job) -> bool:
        """Whether the note was saved with other audio, or the rule changed, since ``job`` was made: the latest wins."""
        with self._lock:
            return self._stopped or any(
                (other.audio, other.rule.fingerprint) != (job.audio, job.rule.fingerprint)
                for other in self._queue
                if other.key == job.key
            )

    def _work(self) -> None:
        while True:
            with self._lock:
                self._current = None
                if not self._first and not self._queue:
                    self._running = False
                    return
                job = self._current = None if self._first else self._queue.popleft()
                work = self._first.popleft() if job is None else partial(self._run, job)
            what = (
                "the change of the triggers' record" if job is None else f"trigger {job.rule.id} on note {job.note_id}"
            )
            try:
                work()
            except Exception:
                logger.exception("%s failed", what)

    def _run(self, job: Job) -> None:
        state = self._known()
        fields = dict(self.col.get_note(job.note_id).items())
        if audio_of(fields.get(job.rule.request.source_field, "")) != job.audio or state.handled(job):
            return
        if state.only_drawn(job):
            job = job._replace(by_toolbar=True)
        beside, request = self._beside(job) if _changes_its_sound(job.rule) else None, job.rule.request
        if job.leaves:
            self._record(job, job.audio, None, beside)
            return
        if beside is not None and request.preset is not None:
            request = request._replace(preset=request.preset._replace(steps=job.steps))
        result = process_note(job.note_id, fields, request, _tools_of(job), replaced_by_image)
        if self.obsolete(job):
            return
        changes = None
        if result.status == "written":
            written = self._alone(lambda: self._store(job, result))
            if written is None:
                return  # the note has other audio now: this result is not about it
            result, changes = written
        handled = self._handled(job, result)
        self._record(job, handled, result.message, beside)
        logger.info("trigger %s: %s note %s: %s", job.rule.id, result.status, job.note_id, result.message)
        if changes is not None:
            self.on_changes(changes)

    def _beside(self, job: Job) -> list[str]:
        """The keys of all rules that change the sound of the job's field."""
        field = job.rule.request.source_field
        rules = (rule for rule in read_rules(job.tools.config) if rule.request.source_field == field)
        return [job._replace(rule=rule).key for rule in rules if _changes_its_sound(rule)]

    def _store(self, job: Job, result: Result) -> tuple[Result, Any] | None:
        """The user may have saved the note meanwhile, so it is read and written in one go."""
        if self.obsolete(job):
            return None
        note = self.col.get_note(job.note_id)
        if audio_of(dict(note.items()).get(job.rule.request.source_field, "")) != job.audio:
            return None
        return self._write(note, result)

    def _write(self, note: Any, result: Result) -> tuple[Result, Any]:
        """Put the new content into the note, unless one of its fields has changed since (F-TRG-03)."""
        for name, (old, new) in result.fields.items():
            if note[name] != old:
                message = f"target field {name!r} changed during trigger processing"
                return result._replace(status="failed", message=message), None
            note[name] = new
        return result, self.col.update_note(note)

    def _handled(self, job: Job, result: Result) -> str | None:
        if result.status == "failed" or not result.audio:
            return None
        source = job.rule.request.source_field
        if result.status != "written" or source not in result.fields:
            return job.audio
        made = audio_of(result.fields[source][1])
        if made is not None and job.chosen_over is not None and not made.lower().endswith(f".{job.chosen_over}"):
            self.on_format_kept(made, job.chosen_over)
        if made is not None:
            with self._lock:  # the rules after this one go on with the new file
                for index, other in enumerate(self._queue):
                    same_field = (other.note_id, other.rule.request.source_field) == (job.note_id, source)
                    if same_field and other.audio == job.audio and other.rule.id != job.rule.id:
                        self._queue[index] = other._replace(audio=made)
        return made


def _tools_of(job: Job) -> Tools:
    """A graph rule has graph settings of its own; the saved ones stand in for those it lacks."""
    own: Mapping[str, Any] = job.rule.request.parameters
    graph = {key: own[key] for key in GRAPH_DEFAULTS if key in own and quick_value(key, own[key]) is not None}
    return job.tools._replace(config={**job.tools.config, **graph}) if graph else job.tools


def replaced_by_image(_html: str, name: str) -> str:
    """A trigger's graph takes the field's place: the note may be edited many times."""
    return f'<img src="{escape(name)}">'
