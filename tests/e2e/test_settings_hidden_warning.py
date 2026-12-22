"""The warning that the Settings button is hidden (F-SET-02). Ported from the original's file of the same name."""

from __future__ import annotations

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.helpers import click_selector, wait_for_js_condition
from tests.e2e.playback_helpers import configure


def test_hidden_settings_warning_expands_thumbnail_in_qt_webview(anki_mw) -> None:
    visible = anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)["visible_editor_buttons"]
    configure(anki_mw, visible_editor_buttons=[button for button in visible if button != "aqe:settings"])
    dialog = open_settings_dialog(anki_mw)
    try:
        inside = '[data-testid="button-settings-settings"] [data-testid="settings-hidden-warning"]'
        wait_for_js_condition(dialog, f"document.querySelector('{inside}') !== null", lambda found: found is True)
        click_selector(dialog, '[data-testid="settings-hidden-warning-thumbnail"]', timeout=5.0)
        wait_for_js_condition(
            dialog,
            """
            (() => {
              const thumbnail = document.querySelector('[data-testid="settings-hidden-warning-thumbnail"]');
              const large = document.querySelector('[data-testid="settings-hidden-warning-expanded-image"]');
              return thumbnail?.getAttribute("aria-expanded") === "true" && large?.naturalWidth > 0;
            })()
            """,
            lambda shown: shown is True,  # naturalWidth: the picture was found and loaded
            timeout=5.0,
        )
    finally:
        dialog.close()
