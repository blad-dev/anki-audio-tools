"""Dialog host (D12, P7, P10): one prepared window serves the whole session."""

from __future__ import annotations

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.helpers import wait_for_condition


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
