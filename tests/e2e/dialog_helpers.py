"""Opening the dialog host through the Tools menu, as a user does."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

from tests.e2e.helpers import wait_for_condition, wait_for_js_condition


def tools_menu(anki_mw):
    holder = [None]

    def find_submenu() -> bool:
        holder[0] = next(
            (
                action.menu()
                for action in anki_mw.form.menuTools.actions()
                if action.menu() and action.menu().title() == "Snappy Audio Editor"
            ),
            None,
        )
        return holder[0] is not None

    wait_for_condition(find_submenu, timeout=5.0, message="Snappy Audio Editor Tools menu did not initialize")
    return holder[0]


def tools_menu_action(anki_mw, label: str):
    return next(action for action in tools_menu(anki_mw).actions() if action.text() == label)


def open_settings_dialog(anki_mw):
    from aqt.qt import QDialog

    before = {id(widget) for widget in QApplication.topLevelWidgets()}
    tools_menu_action(anki_mw, "Settings").trigger()
    holder = [None]

    def opened() -> bool:
        holder[0] = next(
            (
                widget
                for widget in QApplication.topLevelWidgets()
                if isinstance(widget, QDialog)
                and widget.isVisible()
                and hasattr(widget, "run_js")
                and (id(widget) not in before or widget.windowTitle().endswith("Settings"))
            ),
            None,
        )
        return holder[0] is not None

    wait_for_condition(opened, timeout=5.0, message="Settings did not open")
    dialog = holder[0]
    wait_for_js_condition(dialog, "document.body && document.body.dataset.saeDialog", lambda v: v == "ready", timeout=5)
    return dialog
