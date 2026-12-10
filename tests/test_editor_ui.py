"""Tests for injected editor controls bundle wiring."""

from __future__ import annotations

import json
import re
from pathlib import Path

import anki_audio_quick_editor.editor_ui as editor_ui
from anki_audio_quick_editor.editor_ui import EDITOR_WEB_EXPORTS, injection_script

BUNDLE_DIR = Path(editor_ui.__file__).parent / "templates" / "editor"


def _embedded_config(script: str) -> dict:
    match = re.search(r"window\.__AQE_EDITOR_CONFIG__ = (?P<config>\{.*?\});", script)
    assert match is not None
    return json.loads(match.group("config"))


def test_injection_script_embeds_audio_field_indices() -> None:
    script = injection_script([1, 3])
    config = _embedded_config(script)

    assert config["audioFieldIndices"] == [1, 3]
    assert config["audioFieldMetadata"] == {}
    assert config["audioFieldSources"] == {}
    assert config["initialHistoryAvailabilityByField"] == {}
    assert config["initialHistorySnapshotsByField"] == {}
    assert config["editorHistorySize"] == 100
    assert config["pendingEditorIntent"] is None
    assert config["backendEditorContext"] is None
    assert config["repeatPlaybackByDefault"] is True
    assert config["selectionMarkerShiftButtonsEnabled"] is False
    assert config["showGraphByDefault"] is True
    assert config["visibleEditorButtons"] is None
    assert config["splitButtonDefaults"]["repeatPauseSeconds"] == 0.0
    assert config["splitButtonDefaults"]["chorusingPauseSeconds"] == 0.0
    assert config["splitButtonDefaults"]["chorusingAutoAdvanceByDefault"] is False
    assert config["splitButtonDefaults"]["chorusingAutoAdvanceRepeats"] == 3
    assert config["splitButtonDefaults"]["chorusingMarkerIntervalMs"] == 500
    assert config["splitButtonDefaults"]["voiceRecordingCountdownSeconds"] == 0
    assert config["splitButtonDefaults"]["shareTarget"] == "litterbox"
    assert config["splitButtonDefaults"]["sizeReductionMode"] == "normal"
    assert config["splitButtonDefaults"]["sizeReductionBitrateKbps"] == 64
    assert config["splitButtonDefaults"]["sizeReductionSampleRateHz"] == 32000
    assert config["splitButtonDefaults"]["sizeReductionChannels"] == 1
    assert config["splitButtonDefaults"]["pitchHumMode"] == "direct"
    assert config["splitButtonDefaults"]["pauseDetectionAlgorithm"] == "silencedetect"
    assert config["splitButtonDefaults"]["pauseSilencedetectThresholdDb"] == -45.0
    assert config["splitButtonDefaults"]["pauseSilencedetectMinSilenceSeconds"] == 0.30
    assert config["splitButtonDefaults"]["pauseSilencedetectMinSpeechSeconds"] == 0.10
    assert config["splitButtonDefaults"]["pauseSilencedetectPreprocessDenoise"] is True
    assert config["splitButtonDefaults"]["pauseSileroThreshold"] == 0.50
    assert config["splitButtonDefaults"]["pauseSileroMinSilenceSeconds"] == 0.45
    assert config["splitButtonDefaults"]["pauseSileroMinSpeechSeconds"] == 0.10
    assert config["splitButtonDefaults"]["pauseSileroPreprocessDenoise"] is False
    assert config["splitButtonDefaults"]["dpdfnetAttnLimitDb"] == 12.0
    assert config["splitButtonDefaults"]["outputFormat"] == "mp3"
    assert config["splitButtonDefaults"]["graphVoiceRange"] == "general"
    assert config["splitButtonDefaults"]["graphRecordingCondition"] == "auto"
    assert config["splitButtonDefaults"]["graphSmoothness"] == "very_smooth"
    assert config["splitButtonDefaults"]["graphConnectShortDropoutsMs"] == 240
    assert config["splitButtonDefaults"]["graphVoiceLock"] == "balanced"


def test_editor_bundle_contains_bridge_commands() -> None:
    bundle = (BUNDLE_DIR / "editor_bundle.js").read_text(encoding="utf-8")

    assert "window.__aqeEditorDispose" in bundle
    assert "aqe:frontend-log" in bundle
    assert "aqe:show-file" in bundle
    assert "aqe:share" in bundle
    assert "aqe:convert" in bundle
    assert "aqe:reduce-size" in bundle
    assert "aqe:volume-down" in bundle
    assert "aqe:volume-up" in bundle
    assert "aqe:denoise-standard" in bundle
    assert "aqe:rnnoise" in bundle
    assert "aqe:dpdfnet" in bundle
    assert "aqe:voice-only" in bundle
    assert "aqe:redo" in bundle
    assert "aqe:settings" in bundle
    assert "aqe:save-split-defaults" in bundle
    assert ("aqe:" + "remove" + "-noise") not in bundle
    assert "aqe:cancel" not in bundle


def test_injection_script_embeds_repeat_default() -> None:
    script = injection_script([0], repeat_playback_by_default=True)

    assert _embedded_config(script)["repeatPlaybackByDefault"] is True


def test_injection_script_embeds_show_graph_default() -> None:
    script = injection_script([0], show_graph_by_default=True)

    assert _embedded_config(script)["showGraphByDefault"] is True


def test_injection_script_embeds_selection_marker_shift_toggle() -> None:
    script = injection_script([0], selection_marker_shift_buttons_enabled=False)

    assert _embedded_config(script)["selectionMarkerShiftButtonsEnabled"] is False


def test_injection_script_embeds_visible_editor_buttons() -> None:
    script = injection_script([0], visible_editor_buttons=["aqe:play", "aqe:settings"])

    assert _embedded_config(script)["visibleEditorButtons"] == ["aqe:play", "aqe:settings"]


def test_injection_script_embeds_editor_button_modes() -> None:
    script = injection_script(
        [0],
        editor_button_modes={"aqe:play": "icon", "aqe:settings": "text"},
    )

    assert _embedded_config(script)["editorButtonModes"] == {
        "aqe:play": "icon",
        "aqe:settings": "text",
    }


def test_injection_script_embeds_processing_presets() -> None:
    script = injection_script(
        [0],
        processing_presets=[
            {
                "id": "clean_graph",
                "name": "Clean + graph",
                "hasTransforms": True,
                "graphEnabled": True,
            }
        ],
    )

    assert _embedded_config(script)["processingPresets"] == [
        {
            "id": "clean_graph",
            "name": "Clean + graph",
            "hasTransforms": True,
            "graphEnabled": True,
        }
    ]


def test_injection_script_embeds_audio_field_sources() -> None:
    script = injection_script([0, 2], audio_field_sources={0: "front.wav", 2: "back.mp3"})

    assert '"audioFieldSources": {"0": "front.wav", "2": "back.mp3"}' in script


def test_injection_script_embeds_initial_history_availability() -> None:
    script = injection_script(
        [0],
        initial_history_availability_by_field={
            0: {"canUndo": True, "canRedo": False},
        },
    )

    assert _embedded_config(script)["initialHistoryAvailabilityByField"] == {
        "0": {"canUndo": True, "canRedo": False},
    }


def test_injection_script_embeds_initial_history_snapshots() -> None:
    script = injection_script(
        [0],
        initial_history_snapshots_by_field={
            0: {
                "canUndo": True,
                "canRedo": False,
                "undoItems": [{"id": "undo:1", "label": "Shorten pauses"}],
                "redoItems": [],
            },
        },
        editor_history_size=25,
    )

    config = _embedded_config(script)
    assert config["initialHistorySnapshotsByField"] == {
        "0": {
            "canUndo": True,
            "canRedo": False,
            "undoItems": [{"id": "undo:1", "label": "Shorten pauses"}],
            "redoItems": [],
        },
    }
    assert config["editorHistorySize"] == 25


def test_injection_script_embeds_audio_field_metadata() -> None:
    script = injection_script(
        [0],
        audio_field_metadata={
            0: {"bitRate": 128000, "sampleRate": 44100, "channels": 2},
        },
    )

    assert _embedded_config(script)["audioFieldMetadata"] == {
        "0": {"bitRate": 128000, "sampleRate": 44100, "channels": 2},
    }


def test_injection_script_embeds_pending_editor_intent() -> None:
    pending = {
        "autoplay": {
            "expectedDurationMs": None,
            "kind": "once",
            "repeatPauseMs": 0,
            "requireGraphRedraw": True,
        },
        "deliveryId": "delivery-4",
        "expiresAtEpochMs": 123456,
        "schemaVersion": 1,
        "sourceKind": "generated_edit",
        "target": {
            "backendMediaGeneration": 4,
            "editorSessionId": 7,
            "fieldOrd": 0,
            "noteId": 11,
            "sourceFilename": "clip__aqe.mp3",
        },
    }
    script = injection_script(
        [0],
        pending_editor_intent=pending,
    )

    assert _embedded_config(script)["pendingEditorIntent"] == pending


def test_injection_script_embeds_split_button_defaults() -> None:
    script = injection_script(
        [0],
        split_button_defaults={
            "volumeStepDb": 2.5,
            "speedStep": 0.1,
            "repeatPauseSeconds": 2.0,
            "chorusingPauseSeconds": 1.5,
            "chorusingAutoAdvanceByDefault": True,
            "chorusingAutoAdvanceRepeats": 6,
            "pauseAggressiveness": "normal",
            "pauseDetectionAlgorithm": "silero_vad",
            "outputFormat": "mp3",
            "sizeReductionMode": "aggressive",
            "sizeReductionBitrateKbps": 40,
            "sizeReductionSampleRateHz": 22050,
            "sizeReductionChannels": 1,
            "denoiseAlgorithm": "standard",
            "pitchHumMode": "pitch_tier",
            "dpdfnetAttnLimitDb": 18.0,
        },
    )

    assert _embedded_config(script)["splitButtonDefaults"] == {
        "volumeStepDb": 2.5,
        "speedStep": 0.1,
        "repeatPauseSeconds": 2.0,
        "chorusingPauseSeconds": 1.5,
        "chorusingAutoAdvanceByDefault": True,
        "chorusingAutoAdvanceRepeats": 6,
        "pauseAggressiveness": "normal",
        "pauseDetectionAlgorithm": "silero_vad",
        "outputFormat": "mp3",
        "sizeReductionMode": "aggressive",
        "sizeReductionBitrateKbps": 40,
        "sizeReductionSampleRateHz": 22050,
        "sizeReductionChannels": 1,
        "denoiseAlgorithm": "standard",
        "pitchHumMode": "pitch_tier",
        "dpdfnetAttnLimitDb": 18.0,
    }


def test_editor_bundle_keeps_python_window_contract() -> None:
    bundle = (BUNDLE_DIR / "editor_bundle.js").read_text(encoding="utf-8")

    assert "__aqeSetBusy" in bundle
    assert "__aqeSetHistoryAvailability" in bundle
    assert "__aqeSetStatus" in bundle
    assert "__aqeSetVisualizer" in bundle
    assert "__aqeSetLearnerRecordingState" in bundle
    assert "__aqeSetLearnerVisualizer" in bundle
    assert "__aqeSetVisualizerStatus" in bundle
    assert "__aqeGetPlaybackRequest" not in bundle
    assert "__aqeGetCursorIntent" in bundle
    assert "__aqePopFrontendLog" in bundle
    assert "__aqePopPendingGraphAnalysisRequest" in bundle
    assert "__aqeScan" in bundle
    assert "__aqeGraphStateForTest" in bundle


def test_injection_script_restarts_a_loaded_program_instead_of_running_it_again() -> None:
    script = injection_script([0])

    config = script.index("window.__AQE_EDITOR_CONFIG__ = ")
    restart = script.index("window.__aqeEditorInitialize();\n    return;")
    program = script.index("document.createElement('script')")
    assert config < restart < program


def test_injection_script_loads_only_files_that_the_web_server_may_serve() -> None:
    urls = re.findall(r'"(/_addons/[^"]+)"', injection_script([0]))

    paths = [url.removeprefix("/_addons/anki_audio_quick_editor/") for url in urls]
    assert paths == ["templates/editor/editor_bundle.css", "templates/editor/editor_bundle.js"]
    for path in paths:
        assert re.fullmatch(EDITOR_WEB_EXPORTS, path)
        assert (BUNDLE_DIR / path.rpartition("/")[2]).is_file()
