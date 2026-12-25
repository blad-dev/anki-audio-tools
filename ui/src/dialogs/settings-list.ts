// What the Presets and the Triggers tab are: a list on the left, the chosen item's editor on the right, and above them
// what is wrong with any of them. An item is changed where it is; the look and the texts are the original's.
import { button, h } from "../editor/popover";
import { labelled, select, type Option } from "./form";
import { t } from "../shared/t";

export interface ListTexts {
  slug: string; // the test ids start with it
  title: string;
  heading?: string;
  summary: string;
  list: string;
  editor: string;
  choose: string;
  add: readonly [text: string, tip: string];
  none: string;
  unnamed: string;
  nameTip: string;
  copyTip: string;
  deleteTip: string;
}

export interface Item {
  id: string;
  name: string;
}

export const newId = (prefix: string): string => `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
export const copyOf = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

export function tipped<T extends HTMLElement>(node: T, tip: string): T {
  node.title = tip;
  return node;
}

export function action(text: string, testId: string, tip: string, act: () => void, disabled = false): HTMLElement {
  const node = button({ class: "sae-button", "data-testid": testId, ...(disabled && { disabled: "" }) }, text);
  node.addEventListener("click", act);
  return h("span", { title: tip }, node);
}

/** A named choice. A value that is none of the options shows as nothing chosen. */
export function chooser(name: string, testId: string, options: readonly Option[], value: string, tip: string, set: (value: string) => void, note = ""): HTMLElement {
  const node = select(name, testId, options, value);
  node.value = value;
  node.addEventListener("change", () => set(node.value));
  const field = labelled(name, node);
  if (note) field.append(h("span", { class: "sae-note" }, note));
  return tipped(field, tip);
}

export abstract class ListTab<T extends Item> {
  readonly node: HTMLElement;
  protected chosen: T | undefined;
  private head: HTMLElement;
  private problems: HTMLElement;
  private list: HTMLElement;
  private editor: HTMLElement;

  constructor(
    protected items: T[],
    private texts: ListTexts,
  ) {
    const { slug, title, heading, summary, list, editor } = texts;
    this.chosen = items[0];
    this.problems = h("div", { class: "sae-error", role: "alert", "data-testid": `${slug}-validation` });
    this.head = h("div", { class: "sae-section-header" }, heading ? h("h3", {}, heading) : null, h("p", {}, summary));
    this.list = h("aside", { class: "sae-preset-list", "aria-label": list });
    this.editor = h("section", { class: "sae-preset-editor", "aria-label": editor });
    this.node = h(
      "div",
      { class: "sae-stack sae-preset-tab" },
      h("h2", {}, title),
      h("section", { class: "sae-section", "aria-label": heading ?? title }, this.head, h("div", { class: "sae-preset-layout" }, this.list, this.editor)),
    );
  }

  /** The line under an item's name. */
  protected abstract about(item: T): string;
  /** What is wrong with any item. */
  protected abstract wrong(): string[];
  /** A new item; none while it can't be made yet. */
  protected abstract create: (() => T) | undefined;
  protected abstract copy(item: T): T;
  /** A control beside the name, and what follows the first row. */
  protected abstract beside(item: T): HTMLElement | null;
  protected abstract parts(item: T): HTMLElement[];

  /** All of it, as after a change that adds or removes controls. The focus stays, or goes to the first of ``focus`` that can have it. */
  build(...focus: string[]): void {
    const held = this.node.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.testid : undefined;
    this.update();
    this.editor.replaceChildren(...(this.chosen ? this.edit(this.chosen) : [h("div", { class: "sae-preset-empty" }, h("p", {}, this.texts.none))]));
    for (const id of held ? [...focus, held] : []) {
      const node = this.node.querySelector<HTMLElement>(`[data-testid="${id}"]:not(:disabled)`);
      if (!node) continue;
      node.focus();
      break;
    }
  }

  /** The list and what is wrong, as after a change of a value. */
  protected update(): void {
    const { slug, choose, add, unnamed } = this.texts;
    const items = this.items.map((item) => {
      const node = button({ class: "sae-preset-item", "data-testid": `${slug}-list-${item.id}`, ...(item === this.chosen && { "aria-current": "true" }) }, h("span", {}, item.name || unnamed), h("small", {}, this.about(item)));
      node.addEventListener("click", () => this.choose(item));
      return h("div", { title: choose }, node);
    });
    const adding = button({ class: "sae-button sae-primary", "data-testid": `${slug}-add`, ...(!this.create && { disabled: "" }) }, add[0]);
    adding.addEventListener("click", () => this.insert(this.create!()));
    this.list.replaceChildren(...items, h("div", { title: add[1] }, adding));
    const wrong = this.wrong();
    this.problems.replaceChildren(...wrong.map((text) => h("p", {}, text)));
    if (wrong.length) this.head.after(this.problems);
    else this.problems.remove();
  }

  /** ``base``, with a number behind it when another item has that name. */
  protected unique(base: string): string {
    const names = new Set(this.items.map((item) => item.name.trim().toLowerCase()));
    let name = base;
    for (let index = 2; names.has(name.toLowerCase()); index += 1) name = `${base} ${index}`;
    return name;
  }

  private choose(item: T | undefined): void {
    this.chosen = item;
    this.build();
  }

  private insert(item: T): void {
    this.items.push(item);
    this.choose(item);
  }

  private edit(item: T): HTMLElement[] {
    const { slug, nameTip, copyTip, deleteTip } = this.texts;
    const name = h("input", { "data-testid": `${slug}-name` });
    name.value = item.name;
    name.addEventListener("input", () => {
      item.name = name.value;
      this.update();
    });
    const remove = (): void => {
      this.items.splice(this.items.indexOf(item), 1);
      this.choose(this.items[0]);
    };
    const row = h(
      "div",
      { class: "sae-cells" },
      tipped(labelled(t`Name`, name), nameTip),
      this.beside(item),
      h("div", { class: "sae-preset-actions" }, action(t`Duplicate`, `${slug}-duplicate`, copyTip, () => this.insert(this.copy(item))), action(t`Delete`, `${slug}-delete`, deleteTip, remove)),
    );
    return [row, ...this.parts(item)];
  }
}
