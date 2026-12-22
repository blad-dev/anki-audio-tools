"""Opening the dialog host through the Tools menu, as a user does."""

from __future__ import annotations

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_selector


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


def settings_dialog():
    """The Settings window while it is open."""
    opened = import_runtime_addon_module(".settings_dialog")._open
    return opened[0] if opened is not None and opened[0].isVisible() else None


def open_settings_dialog(anki_mw):
    tools_menu_action(anki_mw, "Settings").trigger()
    wait_for_condition(lambda: settings_dialog() is not None, timeout=5.0, message="Settings did not open")
    dialog = settings_dialog()
    wait_for_selector(dialog, ".sae-settings", timeout=5)
    return dialog


def save_settings(dialog) -> None:
    click_selector(dialog, '[data-testid="settings-save"]', timeout=5.0)
    wait_for_condition(lambda: not dialog.isVisible(), timeout=5.0, message="Save did not close the window")
