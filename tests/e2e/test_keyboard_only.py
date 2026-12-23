"""Suite #12 (SPEC §8.4): everything on the toolbar works without a mouse. The keys are real, sent to the window."""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.cursor_helpers import real_mp3
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    sound_filename,
    status_js,
    type_into_field,
    wait_for_generated_file,
    wait_for_single_controls,
)
from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js, wait_for_js_condition

ROOT = '.sae-controls[data-sae-ord="0"]'
# What has the focus: its command or menu, "graph", another control's class, or null outside of ours.
FOCUSED = """(() => {
  const node = document.activeElement;
  if (!node?.closest('.sae-controls, .sae-popover, .sae-menu')) return null;
  const { saeCommand, saeMenu, saeHistory } = node.dataset;
  return saeCommand ?? (saeMenu ? `${saeMenu} menu` : saeHistory ? `${saeHistory} step` : node.className);
})()"""
# Every control that can be used now, in the page's order.
USABLE = f"""Array.from(document.querySelectorAll({json.dumps(ROOT)} + ' :is(button, a[href], input, select, summary)'))
  .filter((node) => node.checkVisibility({{ visibilityProperty: true }}) && !node.disabled)
  .map(({{ className, dataset: {{ saeCommand, saeMenu }} }}) =>
    saeCommand ?? (saeMenu ? `${{saeMenu}} menu` : className))"""


def press(editor, *keys: str) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    def ready() -> bool:
        if QApplication.focusWidget() is None:
            editor.parentWindow.activateWindow()
        return QApplication.focusWidget() is not None

    for key in keys:
        # Without a window manager nothing gives the window its focus back, and Qt aborts the process for a missing one.
        wait_for_condition(ready, timeout=5.0, message="no widget has the focus")
        shift = key.startswith("Shift+")
        modifier = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
        QTest.keyClick(QApplication.focusWidget(), getattr(Qt.Key, f"Key_{key.removeprefix('Shift+')}"), modifier)


def focused_after(editor, key: str) -> str | None:
    """What has the focus once ``key`` has moved it."""
    assert wait_for_js(editor.web, "!!(window.__was = document.activeElement)")  # answered before the key is sent
    press(editor, key)
    wait_for_js_condition(editor.web, "document.activeElement !== window.__was", bool, timeout=5.0)
    return json.loads(wait_for_js(editor.web, f"JSON.stringify({FOCUSED})"))


def go_to(editor, control: str) -> None:
    """Tab until ``control`` has the focus."""
    seen: list[str | None] = []
    while len(seen) < 80:
        seen.append(focused_after(editor, "Tab"))
        if seen[-1] == control:
            return
    raise AssertionError(f"{control} is not reached: {seen}")


def test_tab_reaches_every_control_and_leaves_the_toolbar_again(anki_mw) -> None:
    source = real_mp3(anki_mw, "keyboard_tab.mp3")
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        type_into_field(editor, "Back", 1)
        usable = wait_for_js(editor.web, USABLE)
        assert {"play", "faster", "denoise", "settings", "volume menu"} <= set(usable), usable
        reached = [focused_after(editor, "Shift+Tab")]
        while reached[-1] is not None:
            assert len(reached) <= len(usable) + 1, reached
            reached.append(focused_after(editor, "Shift+Tab"))
        assert reached[:-1] == usable[::-1]
    finally:
        editor.set_note(None)
        parent.close()


def test_an_edit_and_its_menu_without_a_mouse(anki_mw) -> None:
    source = real_mp3(anki_mw, "keyboard_edit.mp3")
    media_dir = Path(anki_mw.col.media.dir())
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        editor.web.setFocus()
        run_js(editor.web, f"document.querySelector({json.dumps(button_selector('play'))}).focus()")
        # Its menu keeps the focus, in both directions, until Escape gives it back to the button.
        go_to(editor, "speed menu")
        press(editor, "Return")
        inside = "!!document.activeElement.closest('.sae-popover')"
        wait_for_js_condition(editor.web, inside, bool, timeout=5.0)
        for key in ("Tab", "Shift+Tab"):
            for _ in range(12):
                focused_after(editor, key)
                assert wait_for_js(editor.web, inside)
        press(editor, "Escape")
        wait_for_js_condition(editor.web, FOCUSED, lambda name: name == "speed menu", timeout=5.0)
        assert wait_for_js(editor.web, "document.querySelector('.sae-popover') === null")
        # An edit by the space bar; the focus stays, so the next key works too.
        go_to(editor, "faster")
        press(editor, "Space")
        faster = wait_for_generated_file(note, media_dir, source.name)
        wait_for_js_condition(editor.web, status_js(), lambda text: text == "Increased speed to x1.5.", timeout=5.0)
        wait_for_js_condition(editor.web, FOCUSED, lambda name: name == "faster", timeout=5.0)
        # What was done, taken back from the list of steps.
        go_to(editor, "undo menu")
        press(editor, "Return")
        wait_for_js_condition(editor.web, FOCUSED, lambda name: name == "undo step", timeout=5.0)
        press(editor, "Return")
        wait_for_condition(lambda: sound_filename(note.fields[0]) == source.name, timeout=5.0, message="not undone")
        wait_for_js_condition(editor.web, FOCUSED, lambda name: name == "undo menu", timeout=5.0)
        go_to(editor, "redo")
        press(editor, "Space")
        wait_for_condition(lambda: sound_filename(note.fields[0]) == faster, timeout=5.0, message="not redone")
        # Nothing is left to redo, so that button is off: the keys go on from Play.
        wait_for_js_condition(editor.web, FOCUSED, lambda name: name == "play", timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()
