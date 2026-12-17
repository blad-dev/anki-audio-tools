"""Order-independent sentinels for process-global E2E isolation (ported from main:e2e).

v2 has no support-incident or debug-log globals yet; the sentinel mutates what v2 has:
the add-on config, the clipboard, the theme, a top-level window and the main window state.
"""

from __future__ import annotations

import copy

import pytest
from PyQt6.QtWidgets import QApplication, QDialog

from tests.e2e.conftest import ADDON_NUMERIC_ID, _canonical_default_config, _save_config_through_runtime_path

WINDOW_TITLE = "SAE isolation sentinel"
pytestmark = pytest.mark.shared_desktop


@pytest.mark.isolation_sentinel(WINDOW_TITLE)
def test_isolation_sentinel_mutates_process_global_state(anki_mw, e2e_process_baseline) -> None:
    from aqt.theme import Theme

    mutated = copy.deepcopy(_canonical_default_config(anki_mw))
    mutated["speed_step"] = 3.0
    _save_config_through_runtime_path(mutated)
    QApplication.clipboard().setText("sae-isolation-mutated")
    other_theme = Theme.DARK if e2e_process_baseline["theme"] != Theme.DARK else Theme.LIGHT
    anki_mw.set_theme(other_theme)
    anki_mw.moveToState("overview")
    window = QDialog(anki_mw)
    window.setWindowTitle(WINDOW_TITLE)
    window.show()
    assert window.isVisible()


def test_isolation_sentinel_observes_canonical_baseline(anki_mw, e2e_process_baseline) -> None:
    baseline = _canonical_default_config(anki_mw)

    assert anki_mw.addonManager.getConfig(ADDON_NUMERIC_ID) == baseline
    assert QApplication.clipboard().text() == e2e_process_baseline["clipboard"]
    assert anki_mw.pm.theme() == e2e_process_baseline["theme"]
    assert anki_mw.state == "deckBrowser"
    assert not any(
        widget.isVisible() and widget.windowTitle() == WINDOW_TITLE for widget in QApplication.topLevelWidgets()
    )
