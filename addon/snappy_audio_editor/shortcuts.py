"""The keyboard shortcuts of the toolbar's buttons and a few more commands (SPEC C20, C31): which key runs which, and
Qt's part in it.

A combination is written as Qt writes it in portable text: "Ctrl+Shift+Z", where Ctrl is a Mac's Command key."""

from __future__ import annotations

import json
import re
import sys
import weakref
from typing import TYPE_CHECKING, Any

from .contracts import KEY_COMMAND_VALUES, TOOLBAR_COMMAND_VALUES

if TYPE_CHECKING:
    from collections.abc import Mapping

KEY = "keyboard_shortcuts"
_COMMANDS = frozenset((*TOOLBAR_COMMAND_VALUES, *KEY_COMMAND_VALUES))
_DEFAULTS = {
    "play": "Ctrl+Shift+Space",
    "graph": "Ctrl+Shift+G",
    "record-voice": "Ctrl+Shift+S",  # speak
    "compare-recording": "Ctrl+Shift+L",  # listen
    "undo": "Ctrl+Shift+Z",
    "redo": "Ctrl+Shift+Y",
}
# Command+Shift+Z is Redo in every program there.
_ON_A_MAC = {"undo": "Ctrl+Shift+J", "redo": "Ctrl+Shift+K"}
# With Ctrl, Alt or Meta, or a function key: any other key is typed text.
_COMBINATION = re.compile(
    r"(?=.*(?:Ctrl|Alt|Meta)\+|(?:Shift\+)?F\d)(?:Meta\+)?(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?"
    r"(?:[A-Z0-9]|F(?:[1-9]|1[0-2])|Space|Left|Right|Up|Down|Home|End|PgUp|PgDown|Ins)"
)
_INSTALLED: weakref.WeakKeyDictionary[Any, list[Any]] = weakref.WeakKeyDictionary()


def default_shortcuts() -> dict[str, str]:
    return {**_DEFAULTS, **(_ON_A_MAC if sys.platform == "darwin" else {})}


def chosen_shortcuts(value: object) -> dict[str, str] | None:
    """What of ``value`` differs from the defaults, "" for a button without one; None when it is no such setting."""
    if not isinstance(value, dict):
        return None
    for command, keys in value.items():
        if command not in _COMMANDS or not isinstance(keys, str):
            return None
        if keys and not _COMBINATION.fullmatch(keys):
            return None
    defaults = default_shortcuts()
    return {command: keys for command, keys in value.items() if keys != defaults.get(command, "")}


def shortcuts(config: Mapping[str, Any]) -> dict[str, str]:
    """The key of every button that has one. Two buttons with the same key: the one the user chose it for has it."""
    value = config.get(KEY)
    chosen = value if isinstance(value, dict) else {}
    chosen = {command: keys for command, keys in chosen.items() if chosen_shortcuts({command: keys}) is not None}
    found: dict[str, str] = {}
    for command, keys in [*chosen.items(), *((c, k) for c, k in default_shortcuts().items() if c not in chosen)]:
        if keys and keys not in found.values():
            found[command] = keys
    return found


def installed(editor: Any) -> bool:
    return editor in _INSTALLED


def install(editor: Any, config: Mapping[str, Any]) -> None:
    """Give ``editor``'s window the shortcuts, in the place of those it had."""
    from aqt.qt import QKeySequence, QShortcut, Qt, qconnect

    remove(editor)
    web = editor.web
    made = []
    for command, keys in shortcuts(config).items():
        shortcut = QShortcut(QKeySequence.fromString(keys, QKeySequence.SequenceFormat.PortableText), web)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.setAutoRepeat(False)
        script = f"window.__snappy&&__snappy.key({json.dumps(command)})"
        qconnect(shortcut.activated, lambda script=script: web.eval(script))
        made.append(shortcut)
    _INSTALLED[editor] = made


def remove(editor: Any) -> None:
    for shortcut in _INSTALLED.pop(editor, []):
        try:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        except RuntimeError:  # it went with its window
            pass
