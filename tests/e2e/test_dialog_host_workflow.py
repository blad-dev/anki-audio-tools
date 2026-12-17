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
