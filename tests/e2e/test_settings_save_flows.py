"""Settings that are changed and saved in one go (F-SET). Ported from the original's e2e/test_settings_save_flows.py."""

from __future__ import annotations

from tests.e2e.conftest import ADDON_NUMERIC_ID
from tests.e2e.dialog_helpers import open_settings_dialog, save_settings
from tests.e2e.helpers import click_selector, trusted_pointer_to_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure


def _selector(test_id: str) -> str:
    return f'[data-testid="{test_id}"]'


def _wait_for(dialog, test_id: str, prop: str, wanted: object) -> None:
    node = f"document.querySelector('{_selector(test_id)}')"
    wait_for_js_condition(dialog, f"{node}?.{prop}", lambda value: value == wanted, timeout=5.0)


def _config(anki_mw) -> dict:
    return anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID)


def test_show_graph_by_default_checkbox_toggles_and_saves_in_one_session(anki_mw) -> None:
    configure(anki_mw, show_graph_by_default=False)
    dialog = open_settings_dialog(anki_mw)
    _wait_for(dialog, "show-graph-by-default", "checked", False)
    for checked in (True, False, True):
        click_selector(dialog, _selector("show-graph-by-default"), timeout=5.0)
        _wait_for(dialog, "show-graph-by-default", "checked", checked)

    trusted_pointer_to_selector(dialog, _selector("settings-save"), click=True)
    wait_for_condition(lambda: not dialog.isVisible(), timeout=5.0, message="Save did not close the window")
    assert _config(anki_mw)["show_graph_by_default"] is True

    reopened = open_settings_dialog(anki_mw)
    try:
        _wait_for(reopened, "show-graph-by-default", "checked", True)
    finally:
        reopened.close()


def _choose_and_save(anki_mw, key: str, test_id: str, before: object, after: object) -> None:
    configure(anki_mw, **{key: before})
    dialog = open_settings_dialog(anki_mw)
    _wait_for(dialog, f"{test_id}-{before}", "ariaChecked", "true")
    click_selector(dialog, _selector(f"{test_id}-{after}"), timeout=5.0)
    _wait_for(dialog, f"{test_id}-{after}", "ariaChecked", "true")
    save_settings(dialog)
    assert _config(anki_mw)[key] == after


def test_pitch_hum_default_mode_select_saves_in_one_session(anki_mw) -> None:
    _choose_and_save(anki_mw, "pitch_hum_mode", "pitch-hum-mode", "direct", "pitch_tier")


def test_share_target_select_saves_in_one_session(anki_mw) -> None:
    _choose_and_save(anki_mw, "share_target", "share-target", "litterbox", "catbox")


def test_settings_dialog_saves_dpdfnet_aggressiveness(anki_mw) -> None:
    _choose_and_save(anki_mw, "dpdfnet_attn_limit_db", "dpdfnet-attn-limit-db", 12, 18)


def test_toolbar_button_mode_toggle_saves_in_one_session(anki_mw) -> None:
    modes = {**_config(anki_mw)["editor_button_modes"], "aqe:play": "text", "aqe:settings": "text"}
    configure(anki_mw, editor_button_modes=modes)
    dialog = open_settings_dialog(anki_mw)
    for slug in ("play", "settings"):
        _wait_for(dialog, f"button-settings-{slug}-mode-icon", "checked", False)
        click_selector(dialog, _selector(f"button-settings-{slug}-mode-icon"), timeout=5.0)
        _wait_for(dialog, f"button-settings-{slug}-mode-icon", "checked", True)
    save_settings(dialog)
    saved = _config(anki_mw)["editor_button_modes"]
    assert {key: saved[key] for key in modes} == {**modes, "aqe:play": "icon", "aqe:settings": "icon"}


def test_what_a_popover_saved_meanwhile_stays(anki_mw) -> None:
    """The window saves only what was changed in it (the original wrote every setting back as it had opened)."""
    configure(anki_mw, speed_step=1.5, show_graph_by_default=False)
    dialog = open_settings_dialog(anki_mw)
    configure(anki_mw, speed_step=2.5)
    click_selector(dialog, _selector("show-graph-by-default"), timeout=5.0)
    save_settings(dialog)
    assert (_config(anki_mw)["speed_step"], _config(anki_mw)["show_graph_by_default"]) == (2.5, True)
