"""E2E tests for background editor work that finishes after the editor closed."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from e2e.conftest import import_runtime_addon_module, runtime_addon_import_path
from e2e.editor_note_helpers import (
    _basic_audio_note,
    _configure_ffmpeg,
    _open_editor,
)
from e2e.helpers import generate_tone, wait_for_condition


@pytest.mark.parametrize("fails", [False, True], ids=["finished", "failed"])
@pytest.mark.allow_error_log(r"boundary failed: editor\.worker\.graph_analysis")
def test_default_graph_result_is_ignored_after_the_editor_closed(
    anki_mw,
    ffmpeg_config,
    monkeypatch,
    fails: bool,
) -> None:
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / f"editor_closed_during_graph_{fails}.wav"
    generate_tone(ffmpeg_config, source, duration_s=0.8)
    note = _basic_audio_note(anki_mw, source.name)
    _configure_ffmpeg(anki_mw, ffmpeg_config, show_graph_by_default=True)

    analyze = import_runtime_addon_module(".prosody_analyzer").analyze_prosody
    started, release = threading.Event(), threading.Event()

    def analyze_after_close(*args: object) -> object:
        started.set()
        assert release.wait(20)
        if fails:
            raise RuntimeError("analysis failed after close")
        return analyze(*args)

    monkeypatch.setattr(
        runtime_addon_import_path(".prosody_cache", "analyze_prosody"),
        analyze_after_close,
    )
    delivered: list[object] = []
    run_on_main = anki_mw.taskman.run_on_main

    def observe_run_on_main(callback) -> None:
        def observed() -> None:
            try:
                callback()
            except Exception as exc:
                delivered.append(exc)
                raise
            delivered.append(None)

        run_on_main(observed if release.is_set() else callback)

    monkeypatch.setattr(anki_mw.taskman, "run_on_main", observe_run_on_main)

    editor, parent = _open_editor(anki_mw, note)
    try:
        wait_for_condition(started.is_set, timeout=20.0)
        editor.cleanup()
        assert editor.web is None
        release.set()
        wait_for_condition(lambda: bool(delivered), timeout=20.0)

        assert delivered == [None]
    finally:
        release.set()
        parent.close()
