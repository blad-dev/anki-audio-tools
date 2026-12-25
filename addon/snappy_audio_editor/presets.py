"""Processing presets: a saved chain of operations with settings of their own, and a graph (F-PRE); pure."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple, cast

from .jobs import TRANSFORMS, discard, job, with_parameters
from .toolbar import GRAPH_DEFAULTS, quick_value

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from .contracts import GraphSettings, PresetOption

KEY = "audio_processing_presets"


class Step(NamedTuple):
    operation: str
    parameters: dict[str, Any]


class Preset(NamedTuple):
    id: str
    name: str
    steps: tuple[Step, ...]
    graph: GraphSettings | None  # how the graph is drawn from the result, if one is wanted


def read_presets(config: dict[str, Any]) -> tuple[Preset, ...]:
    """The saved presets. ValueError, with what is wrong, when one of them is none: the original then showed none."""
    raw = config.get(KEY)
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"{KEY} must be a list")
    presets = tuple(_preset(item) for item in raw)
    _distinct([preset.id for preset in presets], "Duplicate preset ID")
    _distinct([preset.name for preset in presets], "Duplicate preset name", str.casefold)
    return presets


def preset_options(config: dict[str, Any]) -> list[PresetOption]:
    """What the toolbar's Preset menu lists (F-TB-10); nothing when the config's presets are broken."""
    try:
        return [{"id": preset.id, "name": preset.name} for preset in read_presets(config)]
    except ValueError:
        return []


def preset_by_id(config: dict[str, Any], preset_id: object) -> Preset:
    for preset in read_presets(config):
        if preset.id == preset_id:
            return preset
    raise ValueError(f"Unknown processing preset: {preset_id}")


def chosen_format(steps: Sequence[Step], config: dict[str, Any]) -> str | None:
    """The format of the file that ``steps`` end with, if one of them is there to convert."""
    chosen = None
    for step in steps:
        if step.operation == "convert":
            target = with_parameters("convert", config, step.parameters).get("output_format")
            chosen = str(target) if target not in (None, "source") else chosen
        elif step.operation == "reduce_size" and chosen is not None:
            chosen = "mp3"
    return chosen


def run_steps(
    preset: Preset,
    config: dict[str, Any],
    source: Path,
    output_dir: Path,
    artifact_dir: Callable[[str], Path],
    *,
    last_format: str = "source",
) -> Generator[dict[str, Any], Path]:
    """The preset's engine jobs, one after another, each on the file the one before made (F-PRE-01).

    Send each job's output back in. The last output is the caller's; every other file made on the way is deleted,
    the current one too when the run is closed early. The clip keeps its format unless a step converts it;
    ``last_format`` is what the last step writes when none does.
    """
    current = source
    try:
        for index, step in enumerate(preset.steps, 1):
            settings = with_parameters(step.operation, config, step.parameters)
            if step.operation != "convert":
                settings["output_format"] = last_format if index == len(preset.steps) else "source"
            params = job(step.operation, settings, current, output_dir, artifact_dir, name=source.name)
            if params is None:
                continue  # already in that format
            if step.operation == "loudness" and len(preset.steps) > 1:
                params["steps"][0]["always"] = True  # the steps after it need its file
            made = yield params
            if current != source:
                discard(current)
            current = made
    except BaseException:
        if current != source:
            discard(current)
        raise


def _preset(raw: Any) -> Preset:
    if not isinstance(raw, dict):
        raise ValueError("Processing preset must be an object")
    preset_id, name = _text(raw.get("id"), "Preset ID"), _text(raw.get("name"), "Preset name")
    steps = raw.get("steps")
    if not isinstance(steps, list):
        raise ValueError("Preset steps must be a list")
    read = [_step(step) for step in steps]
    _distinct([step_id for step_id, _ in read], "Duplicate preset step ID")
    graph = _graph(raw.get("graph"))
    if not read and graph is None:
        raise ValueError("Processing preset must contain at least one transform step or Graph output")
    return Preset(preset_id, name, tuple(step for _, step in read), graph)


def _step(raw: Any) -> tuple[str, Step]:
    if not isinstance(raw, dict):
        raise ValueError("Preset step must be an object")
    step_id, operation = _text(raw.get("id"), "Preset step ID"), _text(raw.get("operation"), "Preset step operation")
    if operation not in TRANSFORMS:
        raise ValueError(f"Unsupported preset operation: {operation}")
    parameters = raw.get("parameters")
    if parameters is not None and not isinstance(parameters, dict):
        raise ValueError("Preset step parameters must be an object")
    return step_id, Step(operation, parameters or {})


def _graph(raw: Any) -> GraphSettings | None:
    if not isinstance(raw, dict):
        raise ValueError("Preset graph must be an object")
    if not isinstance(raw.get("enabled"), bool):
        raise ValueError("Preset graph enabled must be boolean")
    parameters = raw.get("parameters")
    if not isinstance(parameters, dict):
        raise ValueError("Preset graph parameters must be an object")
    settings: dict[str, Any] = {}
    for key in GRAPH_DEFAULTS:
        value = parameters.get(key)
        # No value of the setting, or out of its range.
        if value is None or isinstance(value, float) or quick_value(key, value) != value:
            raise ValueError(f"Invalid {key}: {value}")
        settings[key.removeprefix("graph_")] = value
    return cast("GraphSettings", settings) if raw["enabled"] else None


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    if not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value.strip()


def _distinct(values: list[str], problem: str, fold: Callable[[str], str] = str) -> None:
    seen: set[str] = set()
    for value in values:
        if fold(value) in seen:
            raise ValueError(f"{problem}: {value}")
        seen.add(fold(value))
