"""Background work may finish after Anki closed the editor it was started from."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from anki_audio_quick_editor import (
    editor_frontend,
    editor_recording_frontend,
    editor_source_metadata,
)
from anki_audio_quick_editor.editor_processing_guard import (
    begin_processing_guard,
    processing_guard_matches_editor,
)
from anki_audio_quick_editor.editor_recording_state import RecorderProjection
from anki_audio_quick_editor.editor_session import EditorSession


def _closed_editor() -> SimpleNamespace:
    """Match ``aqt.editor.Editor.cleanup``, which clears both attributes."""
    return SimpleNamespace(web=None, note=None, currentField=0)


@pytest.mark.parametrize(
    "callback",
    [
        lambda editor: editor_frontend.dispose_editor_frontend_controls(editor),
        lambda editor: editor_frontend.eval_status(editor, "done"),
        lambda editor: editor_frontend.eval_visualizer_status(editor, "done"),
        lambda editor: editor_frontend.set_busy_for_field(editor, 0, False),
        lambda editor: editor_frontend.eval_history_snapshot(editor, 0, {}),
        lambda editor: editor_frontend.eval_history_availability(editor, 0, True, False),
        lambda editor: editor_frontend.eval_with_callback(editor, "1", lambda _result: None),
        lambda editor: editor_source_metadata._emit_response(editor, {"ok": True}),
        lambda editor: editor_recording_frontend.eval_learner_visualizer(editor, 0, {}),
        lambda editor: editor_recording_frontend.eval_learner_recording_state(
            editor, RecorderProjection()
        ),
    ],
    ids=[
        "dispose",
        "status",
        "visualizer_status",
        "busy",
        "history_snapshot",
        "history_availability",
        "callback_query",
        "source_metadata",
        "learner_visualizer",
        "learner_recording_state",
    ],
)
def test_late_frontend_updates_are_ignored_after_the_editor_closed(callback) -> None:
    callback(_closed_editor())


def test_finished_edit_is_stale_after_the_editor_closed() -> None:
    session = EditorSession()
    session.current_filename = "clip.mp3"
    guard = begin_processing_guard(session, field_index=0, source_filename="clip.mp3")
    deps = SimpleNamespace(current_field_index=lambda _editor: 0)

    assert processing_guard_matches_editor(SimpleNamespace(web=object()), session, guard, deps)
    assert not processing_guard_matches_editor(_closed_editor(), session, guard, deps)
