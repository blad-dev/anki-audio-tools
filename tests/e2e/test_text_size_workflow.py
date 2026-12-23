"""The size setting (SPEC C21): the toolbar, its menus and the windows grow, and the mouse still hits what it is on."""

from __future__ import annotations

import os

import pytest

from tests.e2e.cursor_helpers import (
    drag_cursor,
    is_range,
    open_real_graph_editor,
    real_clip,
    shift_drag,
    wait_for_graph,
)
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import button_selector
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, trusted_click

# The boxes in the page's pixels, whatever Chromium counts in (ui/src/editor/size.ts).
BOXES = """(() => {
  const set = Number(document.documentElement.style.getPropertyValue('--sae-size')) || 1;
  const size = 'currentCSSZoom' in Element.prototype ? 1 : set;
  const box = (selector) => {
    const node = document.querySelector(selector);
    if (!node?.checkVisibility()) return null;
    const { left, top, right, bottom } = node.getBoundingClientRect();
    return [left, top, right, bottom].map((value) => value * size);
  };
  return { toggle: box('[data-sae-menu="play"]'), menu: box('.sae-popover'), play: box('[data-sae-command="play"]'),
    tooltip: box('.sae-tooltip'), window: [0, 0, innerWidth, innerHeight] };
})()"""


def _picture(web, name: str) -> None:
    """For a look by hand: SIZE_PICTURES names a folder."""
    if out := os.environ.get("SIZE_PICTURES"):
        from PyQt6.QtTest import QTest

        QTest.qWait(400)
        web.grab().save(f"{out}/{name}.png")


def _within(inner: list[float], outer: list[float]) -> bool:
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


@pytest.mark.parametrize("percent", [100, 150, 200])
def test_the_toolbar_its_menus_and_the_graph_work_at_every_size(anki_mw, percent: int) -> None:
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw), interface_size_percent=percent)
    try:
        height = "getComputedStyle(document.querySelector('.sae-controls')).zoom"
        assert float(wait_for_js(editor.web, height)) == percent / 100
        drag_cursor(editor, 0.5)
        wait_for_graph(editor, lambda s: s["cursorMs"] == pytest.approx(track["durationMs"] / 2, abs=10))
        shift_drag(editor, 0.25, 0.75)
        wait_for_graph(editor, lambda s: is_range(s["selection"], s["durationMs"] / 4, s["durationMs"] * 3 / 4, 10))
        # A real click, where the plot's middle shows, puts the cursor there too.
        trusted_pointer_to_selector(editor.web, '[data-testid="sae-graph-plot-0"]', click=True)
        wait_for_graph(editor, lambda s: s["cursorMs"] == pytest.approx(track["durationMs"] / 2, abs=60))

        trusted_click(editor, '[data-sae-menu="play"]')
        boxes = wait_for_js_condition(editor.web, BOXES, lambda value: value["menu"] is not None)
        menu, toggle = boxes["menu"], boxes["toggle"]
        assert _within(menu, boxes["window"])
        assert menu[0] < toggle[2] and menu[2] > toggle[0], "it is not at its button"
        _picture(editor.web, f"size{percent}")
        gap = max(menu[1] - toggle[3], toggle[1] - menu[3])
        if percent < 200:  # with so little room left beside its button, a menu may cover it
            assert gap == pytest.approx(12 * percent / 100, abs=2)
        trusted_click(editor, '[data-sae-menu="play"]')

        trusted_pointer_to_selector(editor.web, button_selector("play"), click=False)
        boxes = wait_for_js_condition(editor.web, BOXES, lambda value: value["tooltip"] is not None)
        assert _within(boxes["tooltip"], boxes["window"])
        assert boxes["tooltip"][0] < boxes["play"][2] and boxes["tooltip"][2] > boxes["play"][0]
    finally:
        editor.set_note(None)
        parent.close()


def test_the_windows_are_as_large_as_the_setting_says(anki_mw) -> None:
    usual = open_settings_dialog(anki_mw)
    width = usual.width()
    usual.close()
    configure(anki_mw, interface_size_percent=125)
    dialog = open_settings_dialog(anki_mw)
    try:
        assert dialog.web.zoomFactor() == pytest.approx(1.25)
        assert dialog.width() >= width
        wait_for_js_condition(
            dialog.web, "document.querySelector('[data-testid=\"size\"]')?.value", lambda value: value == "125"
        )
        _picture(dialog.web, "settings125")
    finally:
        dialog.close()
    configure(anki_mw, interface_size_percent=100)
    dialog = open_settings_dialog(anki_mw)
    try:
        assert dialog.web.zoomFactor() == 1
    finally:
        dialog.close()
