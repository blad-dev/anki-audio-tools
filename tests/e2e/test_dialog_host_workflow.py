"""Dialog host (D12, P7, P10): one prepared window serves the whole session."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog, settings_dialog, tools_menu_action
from tests.e2e.helpers import click_selector, wait_for_condition, wait_for_js_condition


def _page_builds() -> int:
    work = import_runtime_addon_module("").MAIN_THREAD_WORK
    return sum(1 for item in work if item[0] in {"dialog_host_start_page", "dialog_host_extra_start_page"})


def test_closing_a_dialog_keeps_its_window_for_the_next_open(anki_mw) -> None:
    host = import_runtime_addon_module(".dialog_host").host()
    first = open_settings_dialog(anki_mw)
    first.close()
    wait_for_condition(host.is_ready, timeout=10, message="the closed window was not ready again")
    builds = _page_builds()

    second = open_settings_dialog(anki_mw)
    try:
        assert second is first
        assert second.isVisible() and second.windowTitle().endswith("Settings")
    finally:
        second.close()
    wait_for_condition(lambda: not second.isVisible(), timeout=5, message="dialog did not close")
    assert _page_builds() == builds, "reopening built a new web page"


def _first_shows() -> int:
    return sum(1 for item in import_runtime_addon_module("").MAIN_THREAD_WORK if item[0] == "dialog_host_first_show")


def test_the_session_window_is_shown_once_off_screen_before_the_first_open(anki_mw) -> None:
    host = import_runtime_addon_module(".dialog_host").host()
    host.discard()  # as at startup: no window yet, the idle build makes it
    shows = _first_shows()
    host.prepare()
    wait_for_condition(host.is_ready, timeout=10, message="the session window was not prepared")
    assert _first_shows() == shows + 1, "the idle build did not show the window once"

    dialog = open_settings_dialog(anki_mw)
    try:
        assert dialog.isVisible() and dialog.windowTitle().endswith("Settings")
    finally:
        dialog.close()
    wait_for_condition(lambda: not dialog.isVisible(), timeout=5, message="dialog did not close")
    assert _first_shows() == shows + 1, "opening showed the window off screen again"


def test_ankis_window_stays_one_window_beside_ours(anki_mw) -> None:
    """Asking a window of ours for its id gave each part of Anki's main window one of its own. On Wayland, with an
    interface size other than 100%, Anki's menu bar was then drawn too large and in the wrong place."""
    host = import_runtime_addon_module(".dialog_host").host()
    host.discard()
    host.prepare()
    wait_for_condition(host.is_ready, timeout=10, message="the session window was not prepared")
    open_settings_dialog(anki_mw).close()
    own = [part for part in anki_mw.findChildren(QWidget) if part.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)]
    assert [type(part).__name__ for part in own if not part.isWindow()] == []


def test_what_a_window_is_told_before_it_has_its_page_arrives_after_the_view(anki_mw) -> None:
    host = import_runtime_addon_module(".dialog_host").host()
    client = import_runtime_addon_module(".runtime").client()
    # Its own news come first: "Ready" would replace what this test says.
    wait_for_condition(lambda: client.state == "ready", timeout=20.0, message="the engine did not start")
    told: list[bool] = []  # the state is there a moment before its news, which wait for this thread
    anki_mw.taskman.run_on_main(lambda: told.append(True))
    wait_for_condition(lambda: bool(told), timeout=5.0, message="the main thread's queue stands still")
    host.discard()  # so the window is built while it is open
    tools_menu_action(anki_mw, "Settings").trigger()
    dialog = settings_dialog()
    assert dialog is not None and not dialog.loaded
    try:
        dialog.send({"type": "engine-status", "text": "Told early"})
        click_selector(dialog, '[data-testid="settings-tab-diagnostics"]', timeout=5.0)
        page = "document.querySelector('.sae-tab-panel').textContent"
        wait_for_js_condition(dialog, page, lambda text: "Told early" in text, timeout=5.0)
    finally:
        dialog.close()
