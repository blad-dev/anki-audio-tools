"""The keyboard shortcuts (SPEC C20): which button has which key."""

from __future__ import annotations

import pytest
from snappy_audio_editor.shortcuts import chosen_shortcuts, default_shortcuts, latin_key, shortcuts

DEFAULTS = {
    "play": "Ctrl+Shift+Space",
    "play-from-start": "Ctrl+Shift+W",
    "graph": "Ctrl+Shift+G",
    "record-voice": "Ctrl+Shift+S",
    "compare-recording": "Ctrl+Shift+L",
    "copy-recording": "Ctrl+Shift+K",
    "stop": "Ctrl+Shift+O",
    "undo": "Ctrl+Shift+Z",
    "redo": "Ctrl+Shift+Y",
}


@pytest.fixture(autouse=True)
def _linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")


def test_the_most_used_have_a_key_and_a_mac_other_ones_for_undo_and_redo(monkeypatch: pytest.MonkeyPatch) -> None:
    assert shortcuts({}) == default_shortcuts() == DEFAULTS
    monkeypatch.setattr("sys.platform", "darwin")
    on_a_mac = {"undo": "Ctrl+Shift+J", "redo": "Ctrl+Shift+K", "copy-recording": "Ctrl+Shift+E"}
    on_a_mac["play-from-start"] = "Ctrl+Shift+U"
    assert shortcuts({}) == DEFAULTS | on_a_mac


def test_the_users_own_keys_go_before_the_defaults() -> None:
    config = {"keyboard_shortcuts": {"play": "", "faster": "F6", "slower": "Ctrl+Shift+G"}}
    assert shortcuts(config) == {
        "faster": "F6",
        "play-from-start": "Ctrl+Shift+W",
        "slower": "Ctrl+Shift+G",  # and no longer Graph's
        "record-voice": "Ctrl+Shift+S",
        "compare-recording": "Ctrl+Shift+L",
        "copy-recording": "Ctrl+Shift+K",
        "stop": "Ctrl+Shift+O",
        "undo": "Ctrl+Shift+Z",
        "redo": "Ctrl+Shift+Y",
    }


@pytest.mark.parametrize(
    "broken", [None, 3, [], {"faster": 3}, {"faster": "E"}, {"nothing": "F6"}, {"faster": "Shift+E"}]
)
def test_a_broken_setting_leaves_the_defaults(broken: object) -> None:
    assert shortcuts({"keyboard_shortcuts": broken}) == DEFAULTS
    assert chosen_shortcuts(broken) is None


def test_commands_without_a_toolbar_button_can_have_a_key() -> None:
    """SPEC C31: Compare, the copy of a recording, and Stop."""
    chosen = {"compare-recording": "F6", "copy-recording": "F7", "stop": "Ctrl+Shift+Q"}
    assert chosen_shortcuts(chosen) == chosen


def test_only_what_differs_from_the_defaults_is_kept() -> None:
    assert chosen_shortcuts({"play": "Ctrl+Shift+Space", "redo": "", "faster": "", "graph": "Alt+G"}) == {
        "redo": "",
        "graph": "Alt+G",
    }


@pytest.mark.parametrize("keys", ["F6", "Shift+F6", "Ctrl+Alt+Shift+Left", "Meta+Ctrl+1", "Alt+Space"])
def test_every_key_the_settings_can_make_is_known_to_qt(keys: str) -> None:
    from aqt.qt import QKeySequence

    assert chosen_shortcuts({"faster": keys}) == {"faster": keys}
    sequence = QKeySequence.fromString(keys, QKeySequence.SequenceFormat.PortableText)
    assert sequence.toString(QKeySequence.SequenceFormat.PortableText) == keys


def test_with_a_russian_keyboard_windows_names_the_letter_of_the_key() -> None:
    cyrillic, letter, enter, umlaut = ord("П"), ord("G"), 0x01000004, ord("Ö")
    assert latin_key(cyrillic, letter, "win32") == letter
    assert latin_key(cyrillic, letter, "linux") == cyrillic  # a key code of the system's own, not a letter
    assert latin_key(enter, 0x0D, "win32") == enter
    assert latin_key(umlaut, 0xC0, "win32") == umlaut
    assert latin_key(letter, letter, "win32") == letter
