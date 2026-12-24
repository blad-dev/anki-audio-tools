"""The Settings window's frame (F-SET-01, F-ENT-03). Ported from the original's e2e/test_settings_dialog_shell.py."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, settings_dialog
from tests.e2e.helpers import click_selector, run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure

# Also of the quieter text (SPEC C38), for which Anki's own colour (--fg-subtle) has less.
CONTRAST = """
(() => {
  const app = document.querySelector('.sae-settings');
  if (!app) return null;
  const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const luminance = (color) => {
    canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1);
    const [r, g, b] = Array.from(canvas.getImageData(0, 0, 1, 1).data).map((channel) => {
      const scaled = channel / 255;
      return scaled <= 0.03928 ? scaled / 12.92 : Math.pow((scaled + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const back = luminance(getComputedStyle(app).backgroundColor);
  const contrast = (node) => {
    const fore = luminance(getComputedStyle(node).color);
    return (Math.max(fore, back) + 0.05) / (Math.min(fore, back) + 0.05);
  };
  return {
    bodyNight: document.body.classList.contains('nightMode'),
    htmlNight: document.documentElement.classList.contains('night-mode'),
    contrast: Math.min(...[app, ...app.querySelectorAll('h1,h2,h3,h4,label,p')].map(contrast)),
  };
})()
"""


def test_tools_menu_action_opens_settings_dialog(anki_mw) -> None:
    dialog = open_settings_dialog(anki_mw)
    try:
        assert dialog.isVisible()
        assert dialog.windowTitle() == "Snappy Audio Editor - Settings"
        assert open_settings_dialog(anki_mw) is dialog, "a second click must show the same window"
    finally:
        dialog.close()


def test_the_config_button_of_anki_opens_settings(anki_mw) -> None:
    action = anki_mw.addonManager.configAction(ADDON_NUMERIC_ID)
    assert action() is not False  # False: Anki opens its JSON editor
    wait_for_condition(lambda: settings_dialog() is not None, timeout=5, message="Settings did not open")
    settings_dialog().close()


@pytest.mark.parametrize("already_open", [False, True], ids=["closed before", "open before"])
def test_settings_can_be_used_over_ankis_list_of_add_ons(anki_mw, already_open: bool) -> None:
    """That list blocks all of Anki's windows while it is open, and Settings stood there frozen (owner, 2026-12-24)."""
    from aqt.addons import AddonsDialog

    before = open_settings_dialog(anki_mw) if already_open else None
    listed = AddonsDialog(anki_mw.addonManager)
    try:
        row = next(row for row, addon in enumerate(listed.addons) if addon.dir_name == ADDON_NUMERIC_ID)
        listed.form.addonList.setCurrentRow(row)
        listed.form.config.click()
        wait_for_condition(lambda: settings_dialog() is not None, message="Settings did not open")
        dialog = settings_dialog()
        assert before is None or dialog is before
        box = "document.querySelector('[data-testid=\"compare-after-recording\"]')"
        wait_for_js_condition(dialog, f"!!{box}", bool)
        run_js(dialog, f"{box}.scrollIntoView({{ block: 'center' }})")
        middle = f"(({{ x, y, width, height }}) => [x + width / 2, y + height / 2])({box}.getBoundingClientRect())"
        x, y = wait_for_js_condition(dialog, middle, lambda at: 0 < at[1] < dialog.height())
        # Through the window, as a user's click comes: Qt drops it there when another window blocks this one.
        QTest.mouseClick(
            dialog.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(x), round(y))
        )
        wait_for_js_condition(dialog, f"{box}.checked", bool, timeout=3.0)
        dialog.may_close = None  # what was changed is not saved here
        dialog.close()
        assert QApplication.activeModalWidget() is listed, "the list is in use again"
    finally:
        if settings_dialog() is not None:
            settings_dialog().may_close = None
            settings_dialog().close()
        listed.close()


def test_settings_dialog_uses_anki_dark_theme_classes_and_readable_colors(anki_mw) -> None:
    from aqt.theme import Theme

    previous_theme = anki_mw.pm.theme()
    try:
        for theme, night in ((Theme.DARK, True), (Theme.LIGHT, False)):
            anki_mw.set_theme(theme)
            QApplication.processEvents()
            dialog = open_settings_dialog(anki_mw)
            state = wait_for_js_condition(
                dialog,
                CONTRAST,
                lambda value, night=night: value is not None and value["htmlNight"] is night,
                timeout=10.0,
            )
            dialog.close()
            assert state["bodyNight"] is night
            assert state["contrast"] >= 4.5
    finally:
        anki_mw.set_theme(previous_theme)
        QApplication.processEvents()


def test_the_window_opens_with_the_saved_settings(anki_mw) -> None:
    """The original's test_initial_state_is_embedded: the page never shows other values first."""
    configure(anki_mw, min_speed=0.7, share_target="catbox")
    dialog = open_settings_dialog(anki_mw)
    try:
        value = "document.querySelector('[data-testid=\"%s\"]')?.%s"
        wait_for_js_condition(dialog, value % ("min-speed", "value"), lambda found: found == "0.7", timeout=5)
        wait_for_js_condition(dialog, value % ("share-target-catbox", "ariaChecked"), lambda found: found == "true")
    finally:
        dialog.close()


def test_the_view_has_every_setting(anki_mw) -> None:
    """The original's test_initial_state_shape."""
    module = import_runtime_addon_module(".settings_dialog")
    config = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)
    assert set(module.settings_config(config)) == set(config) - {"_config_version", "share_agreed"}
    about = module.about()
    assert about["collection"] is True
    assert all(about[key] for key in ("version", "addon_id", "folder", "log_file", "platform", "engine_folder"))


def test_reset_asks_first_and_then_restores_the_defaults(anki_mw, monkeypatch) -> None:
    from aqt.qt import QMessageBox

    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    asked = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: asked.append(args[2]) or answers.pop(0))
    configure(anki_mw, speed_step=3.0)
    dialog = open_settings_dialog(anki_mw)
    reset = '[data-testid="settings-reset-defaults"]'
    click_selector(dialog, reset, timeout=5)
    wait_for_condition(lambda: len(asked) == 1, timeout=5, message="Reset did not ask")
    assert dialog.isVisible() and anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["speed_step"] == 3.0

    click_selector(dialog, reset, timeout=5)
    wait_for_condition(lambda: not dialog.isVisible(), timeout=5, message="Reset did not close the window")
    assert asked[1].startswith("Reset all Snappy Audio Editor settings to their defaults?") and "presets" in asked[1]
    defaults = anki_mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID)
    assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID) == defaults


def test_closing_over_unsaved_changes_asks_first(anki_mw, monkeypatch) -> None:
    """SPEC C25: Cancel, Esc and the title bar's button; an unchanged window closes at once."""
    from aqt.qt import QMessageBox

    button = QMessageBox.StandardButton
    answers, asked = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: asked.append(args[2]) or answers.pop(0))
    configure(anki_mw, repeat_playback_by_default=False)
    saved = lambda: anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["repeat_playback_by_default"]  # noqa: E731
    repeat, cancel = '[data-testid="repeat-playback-by-default"]', '[data-testid="settings-cancel"]'

    def changed():
        dialog = open_settings_dialog(anki_mw)
        click_selector(dialog, repeat, timeout=5)
        wait_for_condition(lambda: dialog.controller.unsaved, timeout=5, message="the change was not told")
        return dialog

    dialog = open_settings_dialog(anki_mw)
    dialog.close()
    assert not dialog.isVisible() and not asked

    dialog = changed()
    answers[:] = [button.Cancel, button.Cancel, button.Discard]
    dialog.close()
    click_selector(dialog, cancel, timeout=5)
    wait_for_condition(lambda: len(asked) == 2, timeout=5, message="Cancel did not ask")
    assert dialog.isVisible()
    dialog.close()
    assert not dialog.isVisible() and len(asked) == 3 and saved() is False

    dialog = changed()
    answers[:] = [button.Save]
    dialog.close()
    wait_for_condition(lambda: not dialog.isVisible(), timeout=5, message="Save did not close the window")
    assert saved() is True

    dialog = changed()
    click_selector(dialog, repeat, timeout=5)  # as it was
    wait_for_condition(lambda: not dialog.controller.unsaved, timeout=5, message="the way back was not told")
    dialog.close()
    assert not dialog.isVisible() and len(asked) == 4
