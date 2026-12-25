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
    "play-from-start": "Ctrl+Shift+W",  # wind back
    "graph": "Ctrl+Shift+G",
    "record-voice": "Ctrl+Shift+S",  # speak
    "compare-recording": "Ctrl+Shift+L",  # listen
    "copy-recording": "Ctrl+Shift+K",  # keep
    "stop": "Ctrl+Shift+O",  # off
    "undo": "Ctrl+Shift+Z",
    "redo": "Ctrl+Shift+Y",
}
# Command+Shift+Z is Redo in every program there, and Command+Shift+W closes windows.
_ON_A_MAC = {
    "undo": "Ctrl+Shift+J",
    "redo": "Ctrl+Shift+K",
    "copy-recording": "Ctrl+Shift+E",
    "play-from-start": "Ctrl+Shift+U",
}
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
    """Give ``editor``'s window the shortcuts, in the place of those it had.

    While the focus is in the editor's page they come before all others: the page would take Ctrl+Shift+Z for the text's
    Redo, and in the browser a menu has it, as it has Ctrl+Shift+G (Grade Now). Two shortcuts with one key silence each
    other in Qt, so outside the page a key that a menu has is the menu's alone."""
    from aqt.qt import QAction, QKeySequence, QShortcut, Qt, qconnect

    remove(editor)
    web = editor.web
    menus = {keys.toString() for action in web.window().findChildren(QAction) for keys in action.shortcuts()}
    scripts: dict[str, str] = {}
    made: list[Any] = []
    for command, text in shortcuts(config).items():
        keys = QKeySequence.fromString(text, QKeySequence.SequenceFormat.PortableText)
        script = scripts[keys.toString()] = f"window.__snappy&&__snappy.key({json.dumps(command)})"
        if keys.toString() not in menus:
            shortcut = QShortcut(keys, web)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.setAutoRepeat(False)
            qconnect(shortcut.activated, lambda script=script: web.eval(script))
            made.append(shortcut)
    made.append(_page_keys(web, scripts))
    _INSTALLED[editor] = made


def latin_key(key: int, native: int, platform: str = sys.platform) -> int:
    """The letter that a shortcut names, for a ``key`` of another alphabet: Windows says it as its own ``native`` key
    code, which for A to Z is the letter. Qt itself does this for its shortcuts, but not for the events we look at."""
    other = platform == "win32" and 0x7F < key < 0x01000000  # above are Qt's own: Return, F1 ...
    return native if other and ord("A") <= native <= ord("Z") else key


def _page_keys(web: Any, scripts: Mapping[str, str]) -> Any:
    """Runs the script of a key that is pressed in ``web``, before the page, the menus and other shortcuts get it."""
    from aqt.qt import QApplication, QEvent, QKeyCombination, QKeyEvent, QKeySequence, QObject, Qt, QWidget, qconnect

    class PageKeys(QObject):
        # What has the focus in a web view is a widget in it, which Chromium may replace.
        watched: Any = None

        def watch(self, _old: QWidget | None, now: Any) -> None:
            if now is not None and now is not self.watched and web.isAncestorOf(now):
                self.watched = now
                now.installEventFilter(self)

        def eventFilter(self, _watched: QObject | None, event: QEvent | None) -> bool:  # noqa: N802 - Qt's name
            if event is None or event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                return False
            assert isinstance(event, QKeyEvent)
            pressed = event.keyCombination()
            if (key := latin_key(event.key(), event.nativeVirtualKey())) != event.key():
                pressed = QKeyCombination(event.modifiers(), Qt.Key(key))
            script = scripts.get(QKeySequence(pressed).toString())
            if script is None:
                return False
            event.accept()  # as ShortcutOverride: it comes again as KeyPress, not as a shortcut
            if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                web.eval(script)
            return True

        def setEnabled(self, _on: bool) -> None:  # noqa: N802 - like a QShortcut's, for remove()
            focus_changed.disconnect(self.watch)
            if self.watched is not None:
                self.watched.removeEventFilter(self)

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    focus_changed = app.focusChanged
    keys = PageKeys(web)
    keys.watch(None, app.focusWidget())
    qconnect(focus_changed, keys.watch)
    return keys


def remove(editor: Any) -> None:
    for shortcut in _INSTALLED.pop(editor, []):
        try:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        except RuntimeError:  # it went with its window
            pass
