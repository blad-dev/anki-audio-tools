// The editor's tooltips (F-STA-02): shown at once, also over a disabled button, with the reason it is disabled.
//
// An element's text is its ``title``. The browser would show that late and plainly, so the title is taken off while the
// pointer or the keyboard focus is on the element, and put back when it leaves.
const DISTANCE = 8; // px above the element (or below: too high up, or data-sae-tip="below"), and to the window's edges

import { boxOf, sizeNow } from "./size";
export const TOOLTIP_STYLE =
  ".sae-tooltip{position:fixed;zoom:var(--sae-size,1);z-index:10002;box-sizing:border-box;max-width:min(32ch,calc(100vw/var(--sae-size,1) - 24px));width:max-content;padding:6px 8px;border:1px solid var(--border,rgba(128,128,128,.55));" +
  "border-radius:8px;background:var(--canvas-elevated,Canvas);color:var(--fg,CanvasText);box-shadow:0 10px 24px rgb(0 0 0/18%),inset 0 1px 0 rgb(255 255 255/14%);" +
  'font:11px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;white-space:pre-line;overflow-wrap:anywhere;pointer-events:none}.sae-tooltip[hidden]{display:none}';

/** The button's name, what it does and why it can't now, each once. */
export function tooltipText(node: Element, title: string, reason: string): string {
  const name = node instanceof HTMLButtonElement ? (node.getAttribute("aria-label") ?? node.textContent ?? "") : "";
  const text = name && title !== name && !title.startsWith(`${name}\n`) ? `${name}\n${title}` : title;
  return reason && !text.includes(reason) ? `${text}\n\n${reason}` : text;
}

export class Tooltips {
  private bubble = document.createElement("div");
  private node: HTMLElement | null = null;
  private title = "";
  // The hovered element's text or state may change under the pointer: Play becomes Pause, an edit locks the toolbar.
  private watch = new MutationObserver(() => {
    this.takeTitle();
    if (!this.bubble.hidden) this.show();
  });

  /**
   * ``describe``: the element's own title may give way to another, the reason it is disabled ("" when it isn't), and a
   * picture under the text.
   */
  constructor(private readonly describe: (node: HTMLElement, title: string) => readonly [string, string, HTMLElement?]) {
    this.bubble.className = "sae-tooltip";
    this.bubble.setAttribute("role", "tooltip");
    this.bubble.hidden = true;
    document.body.append(this.bubble);
    document.addEventListener("pointerover", (event) => this.reach(event.target));
    document.addEventListener("focusin", (event) => {
      if (event.target instanceof Element && event.target.matches(":focus-visible")) this.reach(event.target);
    });
    // An edit disables the focused button, which then loses the focus: the pointer resting on it is no news.
    document.addEventListener("focusout", () => {
      if (!this.node?.matches(":hover")) this.leave();
    });
    document.addEventListener("pointerdown", () => this.hide(), true);
    document.addEventListener("keydown", () => this.hide(), true);
    document.addEventListener("scroll", () => this.hide(), { capture: true, passive: true });
    document.documentElement.addEventListener("pointerleave", () => this.leave());
    // The pointer may have been resting on a button while this file loaded. The core gives the buttons their titles
    // right after this.
    queueMicrotask(() => {
      const hovered = document.querySelectorAll(".sae-controls [title]:hover");
      if (hovered.length) this.reach(hovered[hovered.length - 1]);
    });
  }

  hide(): void {
    this.bubble.hidden = true;
  }

  private reach(target: EventTarget | null): void {
    const inside = target instanceof Element ? target : null;
    const found = inside?.closest<HTMLElement>("[title]") ?? null;
    const next = found?.closest(".sae-controls") ? found : null;
    if (this.node?.isConnected && this.node.contains(inside) && (!next || next === this.node || next.contains(this.node))) return;
    this.leave();
    if (!next) return;
    this.node = next;
    this.takeTitle();
    this.watch.observe(next, { attributes: true, attributeFilter: ["title", "disabled", "aria-disabled", "aria-label"] });
    this.show();
  }

  private leave(): void {
    this.hide();
    this.watch.disconnect();
    if (this.node && this.title && !this.node.title) this.node.title = this.title;
    this.node = null;
    this.title = "";
  }

  private takeTitle(): void {
    if (!this.node?.title) return;
    this.title = this.node.title;
    this.node.removeAttribute("title");
  }

  private show(): void {
    const node = this.node;
    if (!node || !this.title) return;
    const [title, reason, picture] = this.describe(node, this.title);
    this.bubble.textContent = tooltipText(node, title, reason);
    if (picture) this.bubble.append(picture);
    this.bubble.hidden = false;
    const anchor = boxOf(node);
    const { width, height } = boxOf(this.bubble);
    const size = sizeNow();
    const [wide, high] = [innerWidth / size, innerHeight / size];
    const left = picture ? anchor.left : anchor.left + anchor.width / 2 - width / 2;
    const top = anchor.top - DISTANCE - height;
    this.bubble.style.left = `${Math.max(DISTANCE, Math.min(left, wide - width - DISTANCE))}px`;
    this.bubble.style.top = `${top >= DISTANCE && node.dataset.saeTip !== "below" ? top : Math.min(anchor.bottom + DISTANCE, high - height - DISTANCE)}px`;
  }
}
