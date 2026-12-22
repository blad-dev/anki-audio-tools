// The reviewer's own part of the page (F-REV): it is there before any toolbar, and small, as every review loads it.
//
// A card brings its own CSS, and rules like `.card button` or `.card div` would win over ours. So the styles of
// editor-core.js and editor-lazy.js are rewritten before the page gets them: each selector gets the weight of ids, and before them
// everything of ours goes back to what the browser makes of it.

const HEAVY = ":not(#_#_#_)"; // three: a card may use Anki's ids, as in `#qa div`
const OURS = ":is(.sae-controls,.sae-tooltip)";
const RESET =
  // `revert` would also take an icon's own attributes away, so its parts are left alone.
  `:where(${OURS},${OURS} :not(svg,svg *))${HEAVY}{all:revert}` +
  `:where(${OURS},${OURS} *)${HEAVY}::before,:where(${OURS},${OURS} *)${HEAVY}::after{all:revert}` +
  `:where(${OURS} svg,${OURS} svg *)${HEAVY}{margin:0;padding:0;border:0;max-width:none;float:none;opacity:1;filter:none;box-shadow:none}` +
  `:where(${OURS} svg)${HEAVY}{transform:none}` +
  // What a card's text hands down.
  `:where(${OURS})${HEAVY}{text-align:start;text-transform:none;text-indent:0;text-shadow:none;letter-spacing:normal;word-spacing:normal;white-space:normal}`;
// Anki's own look of a button, which the reset took away and the editor's page has.
const BUTTON =
  `:where(.fancy ${OURS} button)${HEAVY}{box-shadow:0 2px 1px -1px rgba(20,20,20,.12),0 1px 1px 0 rgba(20,20,20,.06),0 1px 3px 0 rgba(20,20,20,.04)}` +
  `:where(.fancy ${OURS} button:hover)${HEAVY}{box-shadow:0 3px 1px -2px rgba(20,20,20,.2),0 2px 2px 0 rgba(20,20,20,.14),0 1px 5px 0 rgba(20,20,20,.12);` +
  "transition:box-shadow var(--transition) linear}";
// The original's look on a card.
const ON_CARD =
  `.sae-controls${HEAVY}{box-sizing:border-box;clear:both;margin:4px 0;padding:4px 6px;background:rgba(128,128,128,.08)}` +
  `.sae-status${HEAVY}{margin-top:2px}` +
  // Buttons that do not look like one.
  `:is(.sae-help,.sae-status button,.sae-menu-item)${HEAVY}{box-shadow:none}`;
const OPEN = "[data-sae-open]";
const TRIGGER =
  ".sae-review-open{appearance:none;margin:.35rem 0;padding:.35rem .65rem;border:1px solid ButtonBorder;border-radius:6px;" +
  "background:ButtonFace;color:ButtonText;font:inherit;line-height:1.2;cursor:pointer}";

/** ``selector`` with an id's weight in each of its alternatives, before a pseudo-element. */
export function heavy(selector: string): string {
  const parts: string[] = [];
  let depth = 0;
  let start = 0;
  for (let index = 0; index <= selector.length; index += 1) {
    const char = selector[index];
    if (char === "(" || char === "[") depth += 1;
    else if (char === ")" || char === "]") depth -= 1;
    else if (char === undefined || (char === "," && !depth)) {
      parts.push(selector.slice(start, index).trim());
      start = index + 1;
    }
  }
  return parts.map((part) => part.replace(/(::[\w-]+)?$/, `${HEAVY}$1`)).join(",");
}

function rewritten(rules: CSSRuleList): string {
  return Array.from(rules, (rule) => {
    if (rule instanceof CSSStyleRule) return `${heavy(rule.selectorText)}{${rule.style.cssText}}`;
    const inner = rule instanceof CSSKeyframesRule ? null : (rule as CSSGroupingRule).cssRules;
    return inner ? `${rule.cssText.slice(0, rule.cssText.indexOf("{"))}{${rewritten(inner)}}` : rule.cssText;
  }).join("");
}

let first = true; // editor-core.js's styles come first

function isolated(text: string): string {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(text);
  const own = rewritten(sheet.cssRules);
  if (!first) return own;
  first = false;
  return RESET + BUTTON + own + ON_CARD;
}

/**
 * The template's button gives way to the toolbar, which comes at the empty place after it and takes the focus (F-REV-02).
 * After a button in a paragraph, the browser has put that place behind the paragraph.
 */
function open(trigger: HTMLElement): void {
  const key = trigger.dataset.saeOpen;
  const id = `sae-${key}`;
  const place =
    document.getElementById(id) ?? // the field has a second button
    Array.from(document.querySelectorAll(`[data-sae-place="${key}"]`)).find(
      (node) => trigger.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING,
    );
  if (!place) return;
  place.id = id;
  trigger.remove();
  const arrive = (): boolean => {
    const controls = place.nextElementSibling;
    if (!controls?.matches(".sae-controls")) return false;
    controls.scrollIntoView({ block: "nearest", inline: "nearest" });
    controls.querySelector<HTMLElement>("[data-sae-command]")?.focus();
    return true;
  };
  if (arrive()) return;
  const waiting = new MutationObserver(() => {
    if (arrive() || !place.isConnected) waiting.disconnect();
  });
  waiting.observe(document.body, { childList: true, subtree: true });
}

(window as { __snappyStyle?: (text: string) => string }).__snappyStyle = isolated;
document.addEventListener("click", (event) => {
  const trigger = event.target instanceof Element ? event.target.closest<HTMLElement>(OPEN) : null;
  // On a question, or in a preview, no session stands behind the button: its number has no token.
  if (trigger?.dataset.saeOpen?.includes("-")) open(trigger);
});
const style = document.createElement("style");
style.textContent = TRIGGER;
document.head.append(style);
