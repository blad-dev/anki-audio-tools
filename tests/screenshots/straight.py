"""What no picture says by itself: whether the add-on's fields and buttons are straight.

Every pictured state is measured too: the text of buttons and fields is in the middle, choices and fields side by side
have one height and one line, a group starts where its name does, and nothing passes the window's margin.
"""

from __future__ import annotations

from typing import Any

from tests.e2e.helpers import run_js, wait_for_js_condition

CROOKED = r"""
(() => {
  const found = [];
  const OFF = 1.01; // px
  const box = (node) => node.getBoundingClientRect();
  const seen = (node) => box(node).width > 0 && node.checkVisibility({ checkVisibilityCSS: true });
  const ours = (node) => node.closest(".sae-controls") && seen(node);
  const all = (selector, root = document) => [...root.querySelectorAll(selector)].filter(ours);
  const text = (node) => (node.textContent || node.value || "").trim().slice(0, 24);
  const name = (node) => `${node.dataset.testid ?? node.className ?? node.tagName} "${text(node)}"`;
  const middle = (rect) => [(rect.left + rect.right) / 2, (rect.top + rect.bottom) / 2];
  const say = (what, node, ...px) => found.push(`${what}: ${name(node)} ${px.map((n) => n.toFixed(1)).join(" / ")}`);
  const differ = (a, b) => Math.abs(a - b) > OFF;
  const HEIGHT = "higher or lower than its neighbour";

  // Lists of files, steps back and presets are read like lines, from the left.
  const LINES = ".sae-menu-item,.sae-preset-item,.sae-thumbnail,.sae-help";
  for (const node of all(`button:not(${LINES}),.sae-links a,.sae-resource`)) {
    if (!node.textContent.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const [[x], [wanted]] = [middle(range.getBoundingClientRect()), middle(box(node))];
    if (differ(x, wanted)) say("text not in the middle", node, x - wanted);
  }
  for (const node of all("input[type=number],input[type=text],input:not([type]),select")) {
    if (getComputedStyle(node).textAlign !== "center") say("text not in the middle", node);
  }
  for (const node of all("input[type=checkbox]")) {
    if (differ(box(node).width, box(node).height)) say("not square", node, box(node).width, box(node).height);
  }
  for (const group of all("[role=radiogroup],.sae-tabs,.sae-actions,.sae-preset-actions,.sae-path")) {
    const nodes = all("button,select,input:not([type=checkbox])", group);
    for (const node of nodes) {
      if (differ(box(node).height, box(nodes[0]).height)) say(HEIGHT, node, box(node).height, box(nodes[0]).height);
    }
    if (!group.matches("[role=radiogroup]") || !nodes.length) continue;
    const { paddingLeft, borderLeftWidth } = getComputedStyle(group.parentElement);
    const inset = parseFloat(paddingLeft) + parseFloat(borderLeftWidth);
    const [left, wanted] = [box(nodes[0]).left, box(group.parentElement).left + inset];
    if (differ(left, wanted)) say("does not start under its name", nodes[0], left, wanted);
  }
  // Cells side by side: the fields in them stand on one line, whatever kind they are.
  for (const grid of all(".sae-grid,.sae-cells,.sae-caps,.sae-advanced>div,.sae-preset-actions")) {
    const cells = [...grid.children].filter(seen).map((cell) => {
      const controls = all("input,select", cell);
      return { cell, control: controls.length === 1 ? controls[0] : null };
    });
    for (const [index, { cell, control }] of cells.entries()) {
      const before = cells[index - 1];
      if (!control || !before?.control) continue;
      if (box(cell).left < box(before.cell).right) continue; // the next row
      const [mine, other] = [box(control), box(before.control)];
      const [line, wanted] = [middle(mine)[1], middle(other)[1]];
      if (differ(line, wanted)) say("not on its neighbour's line", control, line, wanted);
      if ([control, before.control].some((node) => node.type === "checkbox")) continue;
      if (differ(mine.height, other.height)) say(HEIGHT, control, mine.height, other.height);
    }
  }
  for (const root of all(".sae-run,.sae-settings,.sae-popover", document)) {
    const { paddingLeft, paddingRight } = getComputedStyle(root);
    const right = box(root).right - parseFloat(paddingRight);
    const [last, left] = [all("footer button", root)[0], box(root).left + parseFloat(paddingLeft)];
    if (last && differ(box(last).left, left)) say("not at the window's edge", last, box(last).left, left);
    for (const node of all("button,input,select", root)) {
      if (box(node).right > right + OFF) say("passes the margin", node, box(node).right, right);
    }
  }
  return found;
})()
"""


def crooked(web: Any) -> list[str]:
    run_js(web, f"window.__crooked = {CROOKED.strip()}")
    return wait_for_js_condition(web, "window.__crooked", lambda value: value is not None)
