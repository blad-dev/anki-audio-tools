"""A card's own CSS must not change our controls (the original's e2e/reviewer_css_isolation_helpers.py).

The original checked some properties of some parts; here every computed property of every part is compared with what
it is on a plain card.
"""

from __future__ import annotations

import json

from tests.e2e.helpers import run_js, wait_for_js

# The original's hostile card, with our class names, and what else a card's rules may do to every element.
HOSTILE_CSS = """
.card div { width: 100%; justify-content: space-between; border-color: transparent; padding: 16px; }
.card button { margin: 20px; padding: 24px; border-width: 8px; text-transform: uppercase; }
.card .sae-button { min-width: 36px; padding-left: 10px; padding-right: 10px; }
.card svg { transform: scale(2); }
.card details { display: inline; width: auto; }
.card span, .card strong, .card h4, .card li, .card p, .card a, .card summary {
  font-family: Georgia, serif; font-size: 24px; line-height: 2; margin: 12px; padding: 12px; text-transform: uppercase;
}
.card { text-align: right; letter-spacing: 3px; word-spacing: 9px; text-transform: uppercase; text-indent: 2em; }
.card * { box-shadow: 0 0 9px red; float: left; }
.card input, .card select { width: 100%; font-size: 30px; }
.card *::before { content: "x"; }
#qa div:not(.x) { background: red; }
"""

_DIFFERENCES = """
((css) => {
  const nodes = [...document.querySelectorAll('.sae-controls, .sae-controls *, .sae-tooltip, .sae-tooltip *')];
  const add = (textContent) =>
    document.body.appendChild(Object.assign(document.createElement('style'), { textContent }));
  const names = [...getComputedStyle(document.body)];
  const read = () => nodes.flatMap((node) => ['', '::before', '::after'].map((part) => {
    const style = getComputedStyle(node, part || null);
    return part && ['none', 'normal'].includes(style.content) ? [] : names.map((name) => style.getPropertyValue(name));
  }));
  // Nothing moves, and the card's own text gets no scroll bar, which would shrink the window.
  const still = add('html { overflow: hidden !important } *, *::before, *::after { transition: none !important }');
  const plain = read();
  const card = add(css);
  const hostile = read();
  card.remove();
  still.remove();
  const found = plain.flatMap((before, index) => {
    const node = nodes[Math.floor(index / 3)], after = hostile[index];
    // What is folded away has no layout in Chromium 122 (Anki 25.09), which then makes up its "block-size".
    const folded = node.closest('details:not([open])') && !node.closest('summary');
    return names.flatMap((name, at) => before[at] === after[at] || (folded && name === 'block-size') ? [] :
      [`${node.tagName}.${node.getAttribute('class')} ${index % 3}: ${name} ${before[at]} -> ${after[at]}`]);
  });
  return { nodes: nodes.length, found: [...new Set(found)] };
})
"""


def differences_on_hostile_card(web) -> list[str]:
    """What the hostile CSS changes of the controls now on the page: "part: property plain -> hostile"."""
    # Once: a slow Mac takes seconds for it, and a question asked again and again has it done as often.
    found = f"{_DIFFERENCES.strip()}({json.dumps(HOSTILE_CSS)})"
    run_js(web, f"window.__differences = null; window.__differences = {found}")
    result = wait_for_js(web, "window.__differences", timeout=90.0)
    assert result["nodes"] > 50
    return result["found"]
