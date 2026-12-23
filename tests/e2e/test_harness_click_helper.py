"""Real-WebEngine canaries for the synthetic click contract (ported from main:e2e/test_harness_click_helper.py)."""

from __future__ import annotations

import pytest

from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.helpers import click_selector, run_js, wait_for_js_condition

pytestmark = pytest.mark.shared_desktop


def _install_click_fixture(web, variant: str) -> None:
    run_js(
        web,
        f"""
        (() => {{
          document.querySelector('#sae-click-fixture')?.remove();
          const root = document.createElement('div');
          root.id = 'sae-click-fixture';
          root.innerHTML = `
            <div style="height: 1800px"></div>
            <button id="sae-click-target">Target</button>
            <div id="sae-click-cover"></div>`;
          document.body.appendChild(root);
          const target = root.querySelector('#sae-click-target');
          const cover = root.querySelector('#sae-click-cover');
          target.addEventListener('click', () => {{ window.__saeHarnessClicked = true; }});
          window.__saeHarnessClicked = false;
          if ({variant!r} === 'hidden') target.style.display = 'none';
          if ({variant!r} === 'disabled') target.disabled = true;
          if ({variant!r} === 'pointer-none') target.style.pointerEvents = 'none';
          if ({variant!r} === 'covered') {{
            target.scrollIntoView({{ block: 'center' }});
            // The whole window: a cover the target's size would miss it if the dialog were still laid out afterwards.
            Object.assign(cover.style, {{
              position: 'fixed', inset: '0', width: 'auto', height: 'auto', zIndex: '999999'
            }});
          }}
          return true;
        }})()
        """,
    )


@pytest.fixture
def dialog(anki_mw):
    dialog = open_settings_dialog(anki_mw)
    yield dialog
    # The window and its page are kept for the next opening: what covers it would take the clicks of later tests.
    run_js(dialog, "document.querySelector('#sae-click-fixture').remove()")
    dialog.close()


@pytest.mark.parametrize("variant", ["hidden", "disabled", "pointer-none", "covered"])
def test_click_helper_rejects_non_user_clickable_targets(dialog, variant: str) -> None:
    _install_click_fixture(dialog, variant)
    with pytest.raises(TimeoutError, match="Timed out clicking selector"):
        click_selector(dialog, "#sae-click-target", timeout=0.3)


def test_click_helper_scrolls_offscreen_target_then_checks_real_hit_target(dialog) -> None:
    _install_click_fixture(dialog, "offscreen")
    click_selector(dialog, "#sae-click-target", timeout=2.0)
    wait_for_js_condition(
        dialog,
        "window.__saeHarnessClicked === true",
        lambda value: value is True,
    )
