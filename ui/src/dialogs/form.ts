// The parts the dialogs' forms are built from, with the original's look (settings_ui/src/batch/*.svelte).
import { icon } from "../editor/icons";
import { errorPage } from "../editor/links";
import { named } from "../editor/options";
import { button, h, link } from "../editor/popover";
import { t } from "../shared/t";

/** A named control. ``help`` stands under the name, ``tip`` is the control's tooltip. */
export function field(name: string, control: HTMLElement, { help = "", tip = "" } = {}): HTMLElement {
  return h("label", {}, h("span", {}, name), help ? h("span", { class: "sae-help" }, help) : null, wrapped(control, tip));
}

// The tooltip hangs on the wrapper, so that it also tells about a disabled control.
function wrapped(control: HTMLElement, tip: string): HTMLElement {
  return tip ? h("span", { class: "sae-block", title: tip }, control) : control;
}

/** A named control that says no more than its name. */
export function labelled(name: string, control: HTMLElement): HTMLElement {
  return h("label", { class: "sae-field" }, h("span", {}, name), control);
}

/** A field or a group of choices with an icon before its name and a note under it. */
export function decorated(node: HTMLElement, drawing: string, note = ""): HTMLElement {
  const text = node.firstElementChild!;
  const drawn = h("span", { class: "sae-drawn" });
  drawn.innerHTML = drawing;
  text.classList.add("sae-iconed");
  text.prepend(drawn);
  if (note) text.after(h("span", { class: "sae-note" }, note));
  return node;
}

export function check(name: string, testId: string, checked: boolean, tip: string, set: (value: boolean) => void, of = ""): HTMLElement {
  const box = h("input", { type: "checkbox", "data-testid": testId, ...(of && { "aria-label": `${of}: ${name}` }) }); // of: what the short name is about
  box.checked = checked;
  box.addEventListener("change", () => set(box.checked));
  return h("label", { class: "sae-toggle", ...(tip && { title: tip }) }, box, h("span", {}, name));
}

/** An error: its code, what it says and its help page, if it has one. */
export function coded(code: string, text: string): Array<string | Node> {
  const page = errorPage(code);
  return [`${code}: `, text, ...(page ? [" ", link(page, t`Help`, "")] : [])];
}

export type Option = readonly [value: string, text: string];

export function select(name: string, testId: string, options: readonly Option[], value: string): HTMLSelectElement {
  const node = h("select", { "aria-label": name, "data-testid": testId }, ...options.map(([v, text]) => new Option(text, v)));
  if (options.some(([v]) => v === value)) node.value = value;
  return node;
}

/** Buttons of which one is chosen; ``values`` are [value, text, tooltip]. */
export function choices<T extends string | number>(
  name: string,
  testId: string,
  values: ReadonlyArray<readonly [T, string, string]>,
  value: T,
  choose: (value: T) => void,
): HTMLElement {
  const buttons = values.map(([v, text, tip]) => {
    const node = button({ class: "sae-choice", role: "radio", "aria-checked": String(v === value), "data-testid": `${testId}-${v}`, title: tip }, named(v, text));
    node.addEventListener("click", () => {
      for (const other of buttons) other.setAttribute("aria-checked", String(other === node));
      choose(v);
    });
    return node;
  });
  const group = h("div", { class: "sae-choices", role: "radiogroup", "aria-label": name, "data-testid": testId }, ...buttons);
  return h("div", { class: "sae-field" }, h("span", {}, name), group);
}

export interface NumberOptions {
  range: readonly [number, number];
  step: number;
  unit?: string;
  before?: boolean; // the unit stands before the number
  testId?: string;
  whole?: boolean; // no fractions
}

/** A number with its unit. ``set`` gets what is typed, brought into the range; ``value`` for what is no number. */
export function number(value: number, options: NumberOptions, set: (value: number) => void): HTMLElement {
  const [low, high] = options.range;
  const input = h("input", { type: "number", min: String(low), max: String(high), step: String(options.step), value: String(value) });
  if (options.testId) input.dataset.testid = options.testId;
  let stored = value;
  input.addEventListener("input", () => {
    const typed = options.whole ? Math.round(input.valueAsNumber) : input.valueAsNumber;
    set((stored = Number.isFinite(typed) ? Math.min(high, Math.max(low, typed)) : value));
  });
  // Who leaves the field sees what will be saved.
  input.addEventListener("change", () => {
    input.value = String(stored);
  });
  const unit = options.unit ? h("span", { class: "sae-unit" }, options.unit) : null;
  return h("span", { class: "sae-number" }, ...(options.before ? [unit, input] : [input, unit]));
}

/** An advanced setting: its name with a help mark, and the control under it. */
export function advanced(name: string, help: string, control: HTMLElement, testId: string): HTMLElement {
  return h("label", {}, advancedName(name, help, testId), wrapped(control, help));
}

export function advancedCheck(name: string, help: string, checked: boolean, testId: string, set: (value: boolean) => void): HTMLElement {
  const box = h("input", { type: "checkbox", "data-testid": testId });
  box.checked = checked;
  box.addEventListener("change", () => set(box.checked));
  return h("label", { class: "sae-check" }, h("span", { title: help }, box), advancedName(name, help, testId));
}

function advancedName(name: string, help: string, testId: string): HTMLElement {
  const mark = h("span", { class: "sae-mark", title: help, "data-testid": `${testId}-help` });
  mark.innerHTML = icon("circle-help");
  return h("div", { class: "sae-name" }, h("span", {}, name), mark);
}
