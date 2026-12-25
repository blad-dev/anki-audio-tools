"""Presets and the engine jobs of single operations with settings of their own (F-PRE, F-BAT-03)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from snappy_audio_editor.jobs import TRANSFORMS, job, uses_model, with_parameters
from snappy_audio_editor.presets import Preset, preset_by_id, preset_options, read_presets, run_steps

CONFIG = json.loads((Path(__file__).parents[2] / "addon/snappy_audio_editor/config.json").read_text(encoding="utf-8"))
GRAPH = {
    "graph_voice_range": "general",
    "graph_recording_condition": "auto",
    "graph_smoothness": "very_smooth",
    "graph_connect_short_dropouts_ms": 240,
    "graph_voice_lock": "balanced",
}


def preset(*steps: tuple[str, dict[str, Any]], graph: bool = False, name: str = "Clean") -> dict[str, Any]:
    return {
        "id": name.lower(),
        "name": name,
        "steps": [{"id": f"s{i}", "operation": op, "parameters": p} for i, (op, p) in enumerate(steps)],
        "graph": {"enabled": graph, "parameters": dict(GRAPH)},
    }


def render(operation: str, parameters: dict[str, Any], source: str = "a.mp3", **config: Any) -> dict[str, Any] | None:
    settings = with_parameters(operation, {**CONFIG, **config}, parameters)
    return job(operation, settings, Path("/media") / source, Path("/out"), lambda name: Path("/runs") / name)


def step_of(operation: str, parameters: dict[str, Any], **config: Any) -> dict[str, Any]:
    params = render(operation, parameters, **config)
    assert params is not None
    (step,) = params["steps"]
    return step


def test_the_shipped_preset_denoises_shortens_pauses_and_makes_louder() -> None:
    (shipped,) = read_presets(CONFIG)
    assert shipped.name == "Denoise, shorten pauses, louder" and shipped.graph is None
    assert [step.operation for step in shipped.steps] == ["denoise", "remove_pauses", "volume_up"]
    assert preset_options(CONFIG) == [{"id": "default_clean_shorter_louder", "name": shipped.name}]


@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (lambda p: p.update(id=" "), "Preset ID must not be empty"),
        (lambda p: p.update(name=None), "Preset name must be a string"),
        (lambda p: p.update(steps={}), "Preset steps must be a list"),
        (lambda p: p["steps"].append("faster"), "Preset step must be an object"),
        (lambda p: p["steps"][0].update(id=None), "Preset step ID must be a string"),
        (lambda p: p["steps"][0].update(operation=""), "Preset step operation must not be empty"),
        (lambda p: p.update(graph=None), "Preset graph must be an object"),
        (lambda p: p["graph"].update(parameters=[]), "Preset graph parameters must be an object"),
        (lambda p: p.update(id="fine"), "Duplicate preset ID: fine"),
        (lambda p: p["steps"][0].update(operation="graph"), "Unsupported preset operation: graph"),
        (lambda p: p["steps"][0].update(parameters=3), "Preset step parameters must be an object"),
        (lambda p: p["steps"].append(p["steps"][0]), "Duplicate preset step ID: s0"),
        (lambda p: p.update(steps=[]), "Processing preset must contain at least one transform step or Graph output"),
        (lambda p: p["graph"].update(enabled=1), "Preset graph enabled must be boolean"),
        (lambda p: p["graph"]["parameters"].pop("graph_voice_lock"), "Invalid graph_voice_lock: None"),
        (lambda p: p["graph"]["parameters"].update(graph_voice_range="Bass"), "Invalid graph_voice_range: Bass"),
        (
            lambda p: p["graph"]["parameters"].update(graph_connect_short_dropouts_ms=501),
            "Invalid graph_connect_short_dropouts_ms: 501",
        ),
    ],
)
def test_a_broken_preset_says_what_is_wrong_and_the_menu_lists_none(break_it: Any, message: str) -> None:
    broken = copy.deepcopy(preset(("faster", {})))
    break_it(broken)
    config = {"audio_processing_presets": [preset(("slower", {}), name="Fine"), broken]}
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        read_presets(config)
    assert preset_options(config) == []


def test_ids_and_names_are_distinct_and_an_unknown_id_is_an_error() -> None:
    two = [preset(("faster", {}), name="Fast"), {**preset(("faster", {}), name="FAST"), "id": "other"}]
    with pytest.raises(ValueError, match="Duplicate preset name: FAST"):
        read_presets({"audio_processing_presets": two})
    assert preset_by_id({"audio_processing_presets": two[:1]}, "fast").name == "Fast"
    with pytest.raises(ValueError, match="Unknown processing preset: gone"):
        preset_by_id({"audio_processing_presets": two[:1]}, "gone")


def test_a_graph_only_preset_carries_the_engines_settings() -> None:
    (graph,) = read_presets({"audio_processing_presets": [preset(graph=True)]})
    assert graph.steps == () and graph.graph == {
        "voice_range": "general",
        "recording_condition": "auto",
        "smoothness": "very_smooth",
        "voice_lock": "balanced",
        "connect_short_dropouts_ms": 240,
    }


def test_an_operations_own_parameters_go_before_the_saved_ones() -> None:
    steps = [{"op": "volume", "db": 0.0}, {"op": "speed", "speed": 1.25}]
    params = render("faster", {"speed_step": 1.25})
    assert params is not None and params["steps"] == steps
    params = render("volume_down", {})
    assert params is not None and params["steps"][0] == {"op": "volume", "db": -CONFIG["volume_step_db"]}
    params = render("slower", {"speed_step": 99})  # clamped to the setting's range, then to the slowest speed
    assert params is not None and params["steps"][1]["speed"] == 0.2
    assert step_of("denoise", {"denoise_algorithm": "dpdfnet", "dpdfnet_attn_limit_db": 18.0})["limit_db"] == 18
    assert step_of("denoise", {"denoise_algorithm": "loud"}, denoise_algorithm="rnnoise")["algorithm"] == "rnnoise"


def test_a_level_alone_brings_its_own_numbers_not_the_saved_ones() -> None:
    saved = {"pause_silencedetect_threshold_db": -20.0, "size_reduction_bitrate_kbps": 320}
    assert step_of("remove_pauses", {"pause_aggressiveness": "aggressive"}, **saved)["threshold"] == -52
    own = {"pause_threshold": -33.0, "pause_preprocess_denoise": False}
    step = step_of("remove_pauses", own, **saved)
    assert (step["threshold"], step["preprocess_denoise"]) == (-33.0, False)
    silero = step_of("remove_pauses", {"pause_detection_algorithm": "silero_vad", "pause_threshold": 0.7})
    assert (silero["detector"], silero["threshold"]) == ("silero_vad", 0.7)
    assert step_of("reduce_size", {"size_reduction_mode": "gentle"}, **saved)["bitrate_kbps"] < 320
    assert step_of("reduce_size", {"size_reduction_channels": 1}, **saved)["bitrate_kbps"] == 320


def test_convert_writes_the_format_or_nothing_when_the_file_has_it() -> None:
    params = render("convert", {"target_format": "flac"})
    assert params is not None and (params["format"], params["steps"]) == ("flac", [])
    assert render("convert", {"target_format": "mp3"}) is None


@pytest.mark.parametrize("operation", TRANSFORMS)
def test_every_transform_is_a_job_named_after_its_source(operation: str) -> None:
    params = render(operation, {"target_format": "wav"})
    assert (
        params is not None
        and params["output_stem"].startswith("a__aqe_")
        and params["source"] == str(Path("/media/a.mp3"))
    )


def test_only_denoise_and_detectors_that_need_one_use_a_model() -> None:
    config = {**CONFIG, "pause_silencedetect_preprocess_denoise": False, "pause_silero_preprocess_denoise": False}
    assert uses_model("denoise", config) and not uses_model("faster", config)
    assert not uses_model("remove_pauses", with_parameters("remove_pauses", config, {"pause_threshold": -40}))
    assert uses_model("remove_pauses", with_parameters("remove_pauses", config, {"pause_preprocess_denoise": True}))
    assert uses_model(
        "remove_pauses", with_parameters("remove_pauses", config, {"pause_detection_algorithm": "silero_vad"})
    )


class Run:
    """The engine: every job makes a file."""

    def __init__(
        self,
        folder: Path,
        raw: dict[str, Any],
        source: str = "clip.mp3",
        last_format: str = "source",
        **config: Any,
    ) -> None:
        self.source = folder / source
        self.source.write_bytes(b"clip")
        self.out = folder / "out"
        self.out.mkdir(exist_ok=True)
        (chosen,) = read_presets({"audio_processing_presets": [raw]})
        self.preset: Preset = chosen
        self.steps = run_steps(
            chosen, {**CONFIG, **config}, self.source, self.out, lambda name: folder / name, last_format=last_format
        )

    def make(self, params: dict[str, Any], extension: str) -> Path:
        output = self.out / f"{params['output_stem']}.{extension}"
        output.write_bytes(b"made")
        return output

    def files(self) -> list[Path]:
        return sorted(self.out.iterdir())


def test_the_steps_run_on_each_others_files_and_only_the_last_one_stays(tmp_path: Path) -> None:
    raw = preset(("convert", {"target_format": "wav"}), ("convert", {"target_format": "wav"}), ("faster", {}))
    run = Run(tmp_path, raw, output_format="flac")
    first = next(run.steps)
    assert first["source"] == str(run.source) and first["format"] == "wav"
    made = run.make(first, "wav")
    second = run.steps.send(made)  # the second convert has nothing to do
    # The clip keeps its format: the saved output format is for edits.
    assert second["source"] == str(made) and second["format"] == "source"
    assert second["output_stem"].startswith("clip__aqe_") and second["output_stem"].count("__aqe_") == 1
    last = run.make(second, "wav")
    with pytest.raises(StopIteration):
        run.steps.send(last)
    assert run.files() == [last] and run.source.exists()


def test_only_the_last_step_writes_the_format_that_a_rule_wants(tmp_path: Path) -> None:
    run = Run(tmp_path, preset(("faster", {}), ("volume_up", {})), last_format="mp3")
    first = next(run.steps)
    assert first["format"] == "source"  # encoded once
    assert run.steps.send(run.make(first, "wav"))["format"] == "mp3"


def test_loudness_is_always_made_among_other_steps_and_only_when_needed_alone(tmp_path: Path) -> None:
    alone = next(Run(tmp_path, preset(("loudness", {}))).steps)
    assert alone["steps"] == [{"op": "loudness"}]
    run = Run(tmp_path, preset(("loudness", {}), ("faster", {})))
    assert next(run.steps)["steps"] == [{"op": "loudness", "always": True}]


def test_a_run_closed_early_leaves_nothing(tmp_path: Path) -> None:
    run = Run(tmp_path, preset(("faster", {}), ("faster", {}), ("faster", {})))
    run.steps.send(run.make(next(run.steps), "mp3"))
    run.steps.close()
    assert run.files() == [] and run.source.exists()


def test_presets_that_are_no_list_or_no_objects_are_refused() -> None:
    for presets, message in (
        ({"a": 1}, "audio_processing_presets must be a list"),
        (["fast"], "Processing preset must be an object"),
    ):
        with pytest.raises(ValueError, match=f"^{message}$"):
            read_presets({"audio_processing_presets": presets})


def test_a_step_that_cuts_pauses_notes_what_it_ran_with(tmp_path: Path) -> None:
    run = Run(tmp_path, preset(("remove_pauses", {})), output_format="flac")
    artifacts = next(run.steps)["steps"][0]["artifacts"]
    assert artifacts["config"]["output_format"] == "source"
    assert Path(artifacts["dir"]).parent == tmp_path


def test_a_file_that_is_gone_already_does_not_stop_a_run(tmp_path: Path) -> None:
    run = Run(tmp_path, preset(("faster", {}), ("faster", {}), ("faster", {})))
    first = run.make(next(run.steps), "mp3")
    second = run.make(run.steps.send(first), "mp3")
    first.unlink()
    run.steps.send(second)
    second.unlink()
    run.steps.close()
    assert run.files() == []


def test_a_file_held_by_another_program_does_not_fail_the_preset(tmp_path: Path, held_files: None) -> None:
    run = Run(tmp_path, preset(("faster", {}), ("slower", {})))
    second = run.steps.send(run.make(next(run.steps), "mp3"))
    with pytest.raises(StopIteration):
        run.steps.send(run.make(second, "mp3"))
