"""In-memory undo/redo of one audio file (F-HIS-01, F-TB-19): the original's UndoHistory semantics."""

from __future__ import annotations

import pytest
from snappy_audio_editor.field_session import FieldSession, follow_files, normalize_history_size
from snappy_audio_editor.operations import EditState


def _edit(fs: FieldSession, speed: float, filename: str, summary: str) -> None:
    generation = fs.begin_edit(EditState(speed=speed))
    fs.finish(generation, filename, summary)


def _session_with_three_edits() -> FieldSession:
    fs = FieldSession(7, 0, "source.wav")
    _edit(fs, 1.5, "a.mp3", "Increased speed to x1.5.")
    _edit(fs, 2.25, "b.mp3", "Increased volume by 15 dB.")
    _edit(fs, 1.5, "c.mp3", "Decreased speed to x1.5.")
    return fs


def test_a_new_session_has_nothing_to_undo_or_redo() -> None:
    fs = FieldSession(7, 0, "source.wav")
    assert fs.menus() == ([], [])
    assert fs.jump("undo", 1) is None
    assert fs.jump("redo", 1) is None


def test_undo_menu_lists_the_states_it_returns_to_newest_first() -> None:
    # The original labels an undo entry with the summary of the state it restores; the
    # original audio has none, so its row reads "Previous edit".
    fs = _session_with_three_edits()
    assert fs.menus() == (["Increased volume by 15 dB.", "Increased speed to x1.5.", "Previous edit"], [])


def test_undo_restores_the_previous_file_state_and_summary() -> None:
    fs = _session_with_three_edits()
    assert fs.jump("undo", 1) == "Undid: Increased volume by 15 dB."
    assert (fs.current_filename, fs.state, fs.summary) == ("b.mp3", EditState(speed=2.25), "Increased volume by 15 dB.")
    assert fs.menus() == (["Increased speed to x1.5.", "Previous edit"], ["Decreased speed to x1.5."])


def test_undo_to_the_original_says_original_audio() -> None:
    fs = FieldSession(7, 0, "source.wav")
    _edit(fs, 1.5, "a.mp3", "Increased speed to x1.5.")
    assert fs.jump("undo", 1) == "Undid: Original audio."
    assert (fs.current_filename, fs.state, fs.base_filename) == ("source.wav", EditState(), "source.wav")
    assert fs.menus() == ([], ["Increased speed to x1.5."])


def test_redo_moves_forward_and_a_new_edit_clears_redo() -> None:
    fs = _session_with_three_edits()
    fs.jump("undo", 1)
    assert fs.jump("redo", 1) == "Redid: Decreased speed to x1.5."
    assert fs.current_filename == "c.mp3"
    fs.jump("undo", 1)
    _edit(fs, 3.0, "d.mp3", "Increased volume by 15 dB.")
    assert fs.menus()[1] == []
    assert fs.jump("redo", 1) is None


def test_a_jump_moves_several_steps_and_reports_the_last_one() -> None:
    fs = _session_with_three_edits()
    assert fs.jump("undo", 2) == "Undid: Increased speed to x1.5."
    assert fs.current_filename == "a.mp3"
    assert fs.menus() == (["Previous edit"], ["Increased volume by 15 dB.", "Decreased speed to x1.5."])
    assert fs.jump("redo", 2) == "Redid: Decreased speed to x1.5."
    assert fs.current_filename == "c.mp3"


def test_a_jump_past_the_end_changes_nothing() -> None:
    fs = _session_with_three_edits()
    assert fs.jump("undo", 4) is None
    assert fs.current_filename == "c.mp3"
    assert fs.jump("sideways", 1) is None


def test_history_keeps_only_the_configured_number_of_entries() -> None:
    fs = FieldSession(7, 0, "source.wav")
    fs.history_size = 2
    for index in range(4):
        _edit(fs, 1.0 + index, f"{index}.mp3", f"edit {index}")
    assert fs.menus()[0] == ["edit 2", "edit 1"]
    assert fs.jump("undo", 3) is None


def test_busy_while_an_edit_renders() -> None:
    fs = FieldSession(7, 0, "source.wav")
    generation = fs.begin_edit(EditState(speed=1.5))
    assert fs.busy
    fs.abandon(generation)
    assert not fs.busy


def test_persistent_rows_fill_the_undo_menu_only_while_memory_has_none() -> None:
    fs = FieldSession(7, 0, "a.mp3")
    fs.persistent = ["Increased speed to x1.5."]
    assert fs.menus() == (["Increased speed to x1.5."], [])
    _edit(fs, 1.5, "b.mp3", "Increased volume by 15 dB.")
    assert fs.persistent == []
    assert fs.menus() == (["Previous edit"], [])


def test_restoring_a_persistent_row_sets_the_base_state_and_summary() -> None:
    fs = FieldSession(7, 0, "c.mp3")
    fs.persistent = ["Decreased speed to x1.5.", "Increased volume by 15 dB."]
    assert fs.restore("a.mp3", "source.wav", EditState(speed=1.5), "Increased volume by 15 dB.") == (
        "Undid: Increased volume by 15 dB."
    )
    assert (fs.current_filename, fs.base_filename, fs.state) == ("a.mp3", "source.wav", EditState(speed=1.5))
    assert fs.summary == "Increased volume by 15 dB."
    assert fs.persistent == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [(100, 100), (0, 1), (500, 100), ("7", 7), (12.9, 12), (True, 100), (None, 100), ("x", 100)],
)
def test_history_size_is_normalized_like_the_original(value: object, expected: int) -> None:
    assert normalize_history_size(value) == expected


def test_a_new_note_load_cancels_the_running_edit_so_its_result_is_stale() -> None:
    fs = FieldSession(7, 0, "source.wav")
    generation = fs.begin_edit(EditState(speed=1.5))
    fs.cancel()
    assert not fs.is_current(generation)
    assert not fs.busy
    assert fs.generation != generation


def test_sync_learns_the_file_mtime_and_keeps_the_history_while_nothing_changed() -> None:
    fs = _session_with_three_edits()
    generation = fs.generation
    assert fs.sync("c.mp3", 100) is False
    assert fs.sync("c.mp3", 100) is False
    assert fs.generation == generation
    assert len(fs.undo) == 3


@pytest.mark.parametrize(
    ("filename", "mtime_ns"),
    [("b.mp3", 200), ("other.wav", 100), ("other.wav", None)],
    ids=["file rewritten", "other file", "other file, missing"],
)
def test_sync_resets_the_history_when_the_file_or_its_mtime_changed(filename: str, mtime_ns: int | None) -> None:
    # F-HIS-01: the original resets its session when the field's file or its mtime changes.
    fs = _session_with_three_edits()
    fs.jump("undo", 1)
    fs.persistent = ["Older edit"]
    fs.sync("b.mp3", 100)
    generation = fs.generation
    assert fs.sync(filename, mtime_ns) is True
    assert (fs.base_filename, fs.current_filename, fs.state, fs.summary) == (filename, filename, EditState(), "")
    assert fs.menus() == ([], [])
    assert fs.generation != generation
    assert fs.sync(filename, mtime_ns) is False


def test_sync_resets_for_another_file_before_any_mtime_is_known() -> None:
    fs = _session_with_three_edits()
    assert fs.sync("elsewhere.mp3", None) is True
    assert fs.base_filename == "elsewhere.mp3"


def test_a_transform_result_becomes_the_new_base_and_undo_brings_the_old_base_back() -> None:
    fs = FieldSession(7, 0, "source.wav")
    _edit(fs, 1.5, "fast.wav", "Increased speed to x1.5.")
    generation = fs.begin_edit(EditState(), new_base=True)
    fs.finish(generation, "converted.flac", "Converted audio to FLAC.")
    assert (fs.base_filename, fs.current_filename, fs.state) == ("converted.flac", "converted.flac", EditState())
    assert fs.jump("undo", 1) == "Undid: Increased speed to x1.5."
    assert (fs.base_filename, fs.current_filename, fs.state) == ("source.wav", "fast.wav", EditState(speed=1.5))
    assert fs.jump("redo", 1) == "Redid: Converted audio to FLAC."
    assert fs.base_filename == "converted.flac"


def test_files_keep_their_sessions_by_filename_when_the_field_changes_by_hand() -> None:
    # SPEC C8: a file still in the field keeps its history wherever it moved; a new one starts afresh.
    a, b = FieldSession(7, 0, "a.mp3", 0), FieldSession(7, 0, "b.ogg", 1)
    _edit(b, 1.5, "b2.mp3", "Increased speed to x1.5.")
    made: list[tuple[int, str]] = []

    def make(index: int, name: str) -> FieldSession:
        made.append((index, name))
        return FieldSession(7, 0, name, index)

    moved = follow_files([a, b], ["new.wav", "b2.mp3", "a.mp3"], make)
    assert [fs.current_filename for fs in moved] == ["new.wav", "b2.mp3", "a.mp3"]
    assert moved[1] is b and moved[2] is a and made == [(0, "new.wav")]
    assert [fs.index for fs in moved] == [0, 1, 2]
    assert [fs.key for fs in moved] == ["7:0:0", "7:0:1", "7:0:2"]
    assert b.menus() == (["Previous edit"], [])


def test_a_file_removed_by_hand_loses_its_session_and_any_running_edit() -> None:
    a, b = FieldSession(7, 0, "a.mp3", 0), FieldSession(7, 0, "b.ogg", 1)
    generation = b.begin_edit(EditState(speed=1.5))
    assert follow_files([a, b], ["a.mp3"], lambda index, name: FieldSession(7, 0, name, index)) == [a]
    assert not b.is_current(generation)


def test_the_same_file_twice_gets_two_sessions() -> None:
    a = FieldSession(7, 0, "a.mp3", 0)
    files = follow_files([a], ["a.mp3", "a.mp3"], lambda index, name: FieldSession(7, 0, name, index))
    assert files[0] is a and files[1] is not a and files[1].index == 1


def test_an_edit_that_was_cancelled_never_becomes_current_again() -> None:
    fs = FieldSession(7, 0, "source.wav")
    assert not fs.is_current(0)
    stale = fs.begin_edit(EditState(speed=1.5))
    fs.cancel()
    assert not fs.busy
    fs.abandon(stale)  # its failure arrives late
    newer = fs.begin_edit(EditState(speed=2.0))
    assert fs.is_current(newer) and not fs.is_current(stale)


def test_undo_makes_work_started_before_it_stale() -> None:
    fs = _session_with_three_edits()
    seen = {fs.generation}
    for direction in ("undo", "undo", "redo"):
        fs.jump(direction, 1)
        assert fs.generation not in seen
        seen.add(fs.generation)
    assert fs.begin_edit(EditState()) not in seen


def test_a_state_without_a_summary_is_named_in_the_menu_and_the_status() -> None:
    fs = FieldSession(7, 0, "source.wav")
    _edit(fs, 1.5, "a.mp3", " ")
    fs.jump("undo", 1)
    assert fs.menus() == ([], ["Restored edit"])
    assert fs.restore("b.mp3", "source.wav", EditState(speed=1.5), "") == "Undid: b.mp3"


def test_the_files_a_jump_passes_and_a_base_that_was_deleted() -> None:
    fs = FieldSession(7, 0, "a.wav")
    for name in ("b.mp3", "c.mp3"):
        _edit(fs, 1.5, name, "Faster.")
    assert fs.names("undo", 2) == ["c.mp3", "b.mp3", "a.wav"]
    assert fs.names("undo", 1) == ["c.mp3", "b.mp3"]
    assert fs.names("undo", 3) == fs.names("undo", 0) == fs.names("redo", 1) == fs.names("sideways", 1) == []
    fs.jump("undo", 2)
    assert fs.names("redo", 2) == ["a.wav", "b.mp3", "c.mp3"]
    fs.jump("redo", 1)

    fs.rebase()
    assert (fs.base_filename, fs.current_filename, fs.state) == ("b.mp3", "b.mp3", EditState())
    assert fs.names("undo", 1) == ["b.mp3", "a.wav"]


def test_a_new_session_has_no_copies_yet() -> None:
    assert FieldSession(1, 0, "a.mp3").copies == set()
