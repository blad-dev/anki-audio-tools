"""Graph analysis timing diagnostics."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from anki_audio_quick_editor import editor_analysis
from anki_audio_quick_editor.prosody_types import ProsodyTrack
from tests.thread_fakes import ImmediateThread


def test_finished_analysis_records_analysis_time_and_main_thread_wait(monkeypatch) -> None:
    track = ProsodyTrack(
        duration_ms=8100,
        points=(),
        pitch_min_hz=None,
        pitch_max_hz=None,
        source_filename="clip.mp3",
        analyzer_name="praat-parselmouth",
    )
    breadcrumbs: dict[str, dict[str, object]] = {}
    monkeypatch.setattr(
        editor_analysis,
        "record_breadcrumb",
        lambda event, **kwargs: breadcrumbs.update({event: kwargs}),
    )
    ticks = iter([10.0, 10.25, 10.75])
    monkeypatch.setattr(editor_analysis.time, "perf_counter", lambda: next(ticks))
    deps = MagicMock(
        sessions={},
        is_busy=lambda _session: False,
        config=lambda _editor: {},
        analyze_prosody_cached=lambda _path, _config: track,
        main=lambda _editor, callback: callback(),
        threading=SimpleNamespace(Thread=ImmediateThread),
    )

    editor_analysis.start_field_analysis_async(object(), 0, "clip.mp3", Path("clip.mp3"), None, deps)

    assert breadcrumbs["editor.graph_analysis.finished"]["context"] == {
        "analyzer": "praat-parselmouth",
        "audio_ms": 8100,
        "analysis_ms": 250,
        "main_thread_wait_ms": 500,
    }
    deps.analysis_finished.assert_called_once()
