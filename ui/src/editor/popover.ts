import { boxOf, sizeNow } from "./size";
// The parts the popovers are built from, and their look: the original's (split-popovers.css).

type Child = Node | string | null;

/** An element with its class, attributes (``data-…`` keys included) and children; null children are left out. */
export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attributes: Readonly<Record<string, string>> = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children.filter((child): child is Node | string => child !== null));
  return node;
}

/** A button; ``type`` first, so that no click submits anything. */
export function button(attributes: Readonly<Record<string, string>>, ...children: Child[]): HTMLButtonElement {
  return h("button", { type: "button", ...attributes }, ...children);
}

/** A link the user's browser opens: Anki hands every web address a page asks for to it (F-RUN-05). */
export function link(url: string, text: string, className = "sae-link"): HTMLAnchorElement {
  return h("a", { class: className, href: url, rel: "noopener noreferrer" }, text);
}

/** A slider whose pin shows the value above its thumb. */
export function slider(input: HTMLInputElement): HTMLElement {
  return h("div", { class: "sae-slider" }, h("span", { class: "sae-pin", "aria-hidden": "true" }), input);
}

/** Moves a slider's pin over its thumb, which travels between the track's ends less its own half width. */
export function syncPin(input: HTMLInputElement, text: string): void {
  const pin = input.parentElement?.querySelector<HTMLElement>(".sae-pin");
  if (!pin) return;
  const ratio = (Number(input.value) - Number(input.min)) / (Number(input.max) - Number(input.min));
  pin.textContent = text;
  pin.style.left = `calc(10px + (100% - 20px) * ${Math.min(1, Math.max(0, ratio)).toFixed(4)})`;
}

const DARK = ":is(html.night-mode,body.nightMode,[data-bs-theme=dark])";
const MARGIN = 8; // px kept free at the window's edges
const GAP = 12; // px between the toggle and its popover, the arrow in between
const ARROW = 8; // its half width
const ARROW_INSET = 14; // it stays this far from the popover's corners
const MIN_HEIGHT = 120; // px; in a window with less room than this beside the button, a popover covers it

/**
 * Fixed, not absolute: Anki's field list scrolls (overflow:auto) and would cut a popover off at the last field.
 * Centred under its toggle, or above it when only there is room, and kept beside it while the page scrolls.
 */
export function placePopover(node: HTMLElement, arrow: HTMLElement, toggle: HTMLElement): void {
  const anchor = boxOf(toggle);
  const size = sizeNow();
  const [wide, high] = [innerWidth / size, innerHeight / size];
  const scrolled = node.scrollTop;
  node.style.maxHeight = ""; // its own height, from its styles
  const { width, height } = boxOf(node);
  const below = high - anchor.bottom - GAP - MARGIN;
  const above = anchor.top - GAP - MARGIN;
  const up = height > below && above > below;
  const room = Math.max(MIN_HEIGHT, up ? above : below);
  if (height > room) node.style.maxHeight = `${room}px`; // it scrolls: a button past the window can't be reached
  node.scrollTop = scrolled;
  const shown = Math.min(height, room);
  const middle = anchor.left + anchor.width / 2;
  const clamp = (value: number, most: number): number => Math.max(MARGIN, Math.min(value, most - MARGIN));
  const left = clamp(middle - width / 2, wide - width);
  const top = clamp(up ? anchor.top - GAP - shown : anchor.bottom + GAP, high - shown);
  node.style.left = `${left}px`;
  node.style.top = `${top}px`;
  arrow.classList.toggle("up", up);
  arrow.style.left = `${Math.max(left + ARROW_INSET, Math.min(middle, left + width - ARROW_INSET)) - ARROW}px`;
  arrow.style.top = `${up ? top + shown : top - ARROW}px`;
}

// The accent colours need color-mix() (Chromium 111); older ones keep the plain values.
/** A dropdown's list is a window of the browser's own, white unless its options have a background. */
export const OPTION_STYLE = ".sae-controls option{background:var(--canvas-elevated,Field);color:var(--fg,FieldText)}";
/** Fields have their text in the middle; a number's arrows, there under the pointer only, take no room from it. */
export const FIELD_STYLE =
  ".sae-controls :is(input,select){text-align:center;text-align-last:center}.sae-controls input[type=number]{position:relative}" +
  ".sae-controls input[type=number]::-webkit-inner-spin-button{position:absolute;inset:0 2px 0 auto;height:auto;margin:0}";
export const NAMED_STYLE = ".sae-named{display:grid;justify-items:center;line-height:1.2}.sae-named small{font-size:.82em;font-weight:400;opacity:.8}";

export const POPOVER_STYLE =
  OPTION_STYLE +
  // An error is marked in red; its text stays as readable as any other.
  '.sae-controls .sae-status[data-kind="error"]{margin-top:4px;padding:6px 9px;border:1px solid rgb(220 38 38/55%);border-left:4px solid #dc2626;border-radius:6px;background:rgb(220 38 38/14%)}' +
  FIELD_STYLE +
  ".sae-controls{--sae-accent-line:#1d4ed8;--sae-accent-text:#123a8c;--sae-accent-soft:rgb(29 78 216/20%);--sae-focus:rgb(29 78 216/34%)}" +
  "@supports (color:color-mix(in srgb,red,blue)){.sae-controls{--sae-accent-line:color-mix(in srgb,#1d4ed8 76%,var(--sae-border));" +
  "--sae-accent-text:color-mix(in srgb,#123a8c 86%,currentColor)}}" +
  `${DARK} .sae-controls{--sae-accent-line:rgb(145 181 255/82%);--sae-accent-text:rgb(225 236 255);--sae-accent-soft:rgb(83 133 255/34%);--sae-focus:rgb(145 181 255/48%)}` +
  ".sae-menu,.sae-menu *,.sae-help-body,.sae-help-body *{box-sizing:border-box}" +
  ".sae-menu{position:fixed;z-index:10000;display:grid;align-content:start;min-width:180px;width:max-content;max-width:min(300px,calc(100vw/var(--sae-size,1) - 16px));" +
  "max-height:280px;overflow:hidden auto;padding:10px;border:1px solid var(--sae-border);border-radius:8px;color:var(--fg,CanvasText);" +
  "background:var(--canvas,Canvas);box-shadow:0 10px 24px rgb(0 0 0/22%)}" +
  // Half of a square standing on its corner, in the menu's colours, over the menu's edge.
  ".sae-menu-arrow{position:fixed;z-index:10001;width:16px;height:9px;overflow:hidden;pointer-events:none}.sae-menu-arrow.up{margin-top:-1px}" +
  '.sae-menu-arrow::before{content:"";position:absolute;left:2px;top:3px;width:12px;height:12px;box-sizing:border-box;transform:rotate(45deg);background:var(--canvas,Canvas);border:1px solid var(--sae-border)}' +
  ".sae-menu-arrow.up::before{top:-6px}" +
  ".sae-menu-item{font:inherit;text-align:left;margin:0;padding:6px 8px;border:0;border-radius:5px;background:transparent;color:inherit;cursor:pointer;overflow-wrap:anywhere}" +
  ".sae-menu-item:is(:hover,:focus-visible){background:var(--sae-accent-soft)}.sae-menu-drawn{display:flex;align-items:center;gap:8px}" +
  ".sae-menu-anchor{position:absolute;width:1px;height:1px;outline:0;pointer-events:none}" +
  '.sae-menu-item[aria-checked="true"]::before{content:"✓ "}.sae-menu-item[aria-checked="false"]::before{content:"   ";white-space:pre}' +
  ".sae-popover{gap:8px;min-width:210px;max-height:calc(100vh/var(--sae-size,1) - 16px)}.sae-popover p{margin:0}" +
  '.sae-popover[data-kind="graph"]{width:300px}.sae-popover[data-kind="play"]{min-width:240px}' +
  ".sae-pop-head,.sae-pop-range{display:flex;align-items:center;justify-content:space-between}.sae-pop-head{gap:8px}" +
  ".sae-pop-head>strong,.sae-pop-head>label{flex:1 1 auto}.sae-pop-head>strong{font-weight:400}.sae-pop-range{font-size:11px}" +
  ".sae-pop-number{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:700;color:var(--sae-subtle,GrayText)}" +
  ".sae-menu :is(input[type=number],select){height:24px;margin:0;padding:2px 5px;border:1px solid var(--sae-border);border-radius:5px;" +
  "background:var(--canvas-elevated,Field);color:var(--fg,CanvasText);font:inherit;font-size:11px;font-weight:400}" +
  ".sae-menu input[type=number]{width:66px}.sae-menu input[type=checkbox]{margin:0}" +
  ".sae-menu :is(input,select,button,a,summary):focus-visible{outline:2px solid var(--sae-focus);outline-offset:1px}" +
  ".sae-pop-preset{display:grid;gap:6px;font-size:11px;font-weight:700}.sae-menu .sae-pop-preset>select{box-sizing:border-box;width:100%;height:auto;min-height:30px;padding:4px 8px;" +
  "font:inherit;font-weight:400;border:1px solid var(--border,ButtonBorder);border-radius:6px;background:var(--canvas-elevated,Field);color:var(--fg,FieldText)}" +
  ".sae-pop-desc{font-size:11px;line-height:1.4;color:var(--sae-subtle,GrayText)}" +
  ".sae-link{color:inherit;text-decoration:underline;text-underline-offset:2px;white-space:nowrap}.sae-pop-desc .sae-link{margin-left:6px}.sae-link:hover{color:LinkText}" +
  ".sae-pop-check{display:flex;align-items:center;gap:7px;cursor:pointer}" +
  ".sae-slider{position:relative;padding-top:24px}.sae-slider>input{display:block;width:100%;margin:0}" +
  ".sae-pin{position:absolute;top:0;transform:translateX(-50%);display:grid;place-items:center;min-width:24px;height:18px;padding:0 6px;border:1px solid var(--sae-border);" +
  "border-radius:999px;background:var(--canvas-elevated,Field);font-size:10px;font-weight:700;white-space:nowrap;pointer-events:none}" +
  ".sae-pin::after{content:'';position:absolute;left:50%;bottom:-3px;width:5px;height:5px;transform:translateX(-50%) rotate(45deg);background:inherit;" +
  "border:solid var(--sae-border);border-width:0 1px 1px 0}" +
  ".sae-pop-row{display:flex;flex-wrap:wrap;gap:5px}.sae-pop-runs{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:7px}" +
  // Under .sae-menu, so that Anki's own style of every button does not win.
  ".sae-menu .sae-pop-button{display:inline-flex;align-items:center;justify-content:center;margin:0;min-height:24px;padding:3px 6px;border:1px solid var(--sae-border);border-radius:7px;" +
  "background:transparent;color:inherit;font:inherit;font-size:11px;cursor:pointer}.sae-pop-button>svg{display:block}" +
  '.sae-menu .sae-pop-button:is([aria-checked="true"],[aria-pressed="true"]){border-color:var(--sae-accent-line);box-shadow:inset 0 0 0 1px var(--sae-accent-line);color:var(--sae-accent-text)}' +
  ".sae-menu .sae-pop-run{min-width:62px;min-height:26px;padding:4px 8px;font-size:12px;font-weight:700;background:var(--sae-accent-soft);border-color:var(--sae-accent-line);box-shadow:inset 0 0 0 1px var(--sae-accent-line);color:var(--sae-accent-text)}" +
  NAMED_STYLE +
  ".sae-menu .sae-pop-save{flex:0 0 auto;width:24px;padding:3px;justify-content:center}" +
  ".sae-menu .sae-pop-save.saved{background:var(--sae-accent-soft);border-color:var(--sae-accent-line);box-shadow:inset 0 0 0 1px var(--sae-accent-line)}" +
  ".sae-pop-group{display:grid;gap:4px}.sae-pop-extra[hidden]{display:none}.sae-pop-group h4{margin:0;font-size:11px;font-weight:700}.sae-pop-group .sae-pop-row{margin-top:2px}.sae-pop-field{margin-top:10px}.sae-pop-field h4{font-size:.8rem}" +
  ".sae-advanced summary{cursor:pointer;font-size:11px;font-weight:700;color:var(--sae-subtle,GrayText)}.sae-advanced[open]{display:grid}.sae-advanced .sae-source-info{margin:6px 0 2px}" +
  ".sae-caps{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:8px;margin-top:10px}.sae-cap{display:grid;align-content:end;gap:4px;font-size:11px}" +
  ".sae-cap>span{display:flex;align-items:center;gap:5px}.sae-cap .sae-cap-help{display:inline-flex;color:var(--sae-subtle,GrayText)}" +
  ".sae-menu .sae-cap>:is(input:not([type=checkbox]),select){width:100%;min-width:0;height:30px;padding:4px 8px;border-radius:6px;font-size:12px}" +
  ".sae-cap-check{display:flex;align-items:center;align-self:end;gap:6px;min-height:30px}";
