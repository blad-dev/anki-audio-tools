// The Settings window (F-SET-01): its frame, tabs and footer. The tabs write into one copy of the config, which Save
// sends to Python; the look and the texts are the original's (settings_ui/src/settings).
import type { DialogCommand, DialogEvent, NoteTypesEvent, SettingsConfig, SettingsView } from "../shared/contracts";
import { errorPage } from "../editor/links";
import { button, h, link } from "../editor/popover";
import { generalPanel } from "./settings-general";
import { PresetsTab } from "./settings-presets";
import { TriggersTab, settleRules } from "./settings-triggers";

interface Tab {
  name: string;
  testId: string;
  panel: () => HTMLElement;
}

export class SettingsDialog {
  private config: SettingsConfig;
  private panel = h("section", { class: "sae-tab-panel", role: "tabpanel" });
  private error = h("p", { class: "sae-error", "data-testid": "save-error" });
  private tabs: HTMLElement;
  private asked = false;
  private noteTypes: NoteTypesEvent["note_types"] | undefined;
  private triggers: TriggersTab | undefined;

  constructor(
    root: HTMLElement,
    view: SettingsView,
    private send: (command: DialogCommand) => void,
  ) {
    this.config = view.config;
    const tabs: Tab[] = [
      { name: "General", testId: "general", panel: () => generalPanel(this.config, () => this.askNoteTypes()) },
      { name: "Presets", testId: "presets", panel: () => new PresetsTab(this.config).node },
      { name: "Triggers", testId: "triggers", panel: () => this.triggersPanel() },
    ];
    this.tabs = h("div", { class: "sae-tabs", role: "tablist", "aria-label": "Settings sections" }, ...tabs.map((tab) => this.tab(tab)));
    root.replaceChildren(
      h(
        "div",
        { class: "sae-controls sae-settings" },
        h(
          "header",
          { class: "sae-hero" },
          h(
            "div",
            {},
            h("p", { class: "sae-eyebrow" }, "Snappy Audio Editor"),
            h("h1", {}, "Snappy Audio Editor Settings"),
            h("p", { class: "sae-summary" }, "Tune quick inline audio edits while keeping original Anki media untouched."),
          ),
          h("div", { class: "sae-hero-meta" }, h("div", { class: "sae-version" }, `v${view.about.version}`)),
        ),
        this.tabs,
        this.panel,
        this.footer(),
      ),
    );
    (this.tabs.firstElementChild as HTMLElement).click();
  }

  reason(): string {
    return "";
  }

  receive(event: DialogEvent): void {
    if (event.type === "note-types") {
      this.noteTypes = event.note_types;
      if (this.triggers?.node.isConnected) this.triggers.know(this.noteTypes);
    }
    if (event.type !== "settings-error") return;
    const page = errorPage(event.code);
    this.error.replaceChildren(`${event.code}: `, event.text, ...(page ? [" ", link(page, "Help", "")] : []));
    this.tabs.before(this.error);
    this.error.scrollIntoView?.({ block: "nearest" });
  }

  private tab({ name, testId, panel }: Tab): HTMLElement {
    const node = button({ class: "sae-tab", role: "tab", "data-testid": `settings-tab-${testId}` }, name);
    node.addEventListener("click", () => {
      for (const other of this.tabs.children) other.setAttribute("aria-selected", String(other === node));
      this.panel.replaceChildren(panel());
    });
    return node;
  }

  private footer(): HTMLElement {
    const action = (name: string, id: string, act: () => void, look = ""): HTMLElement => {
      const node = button({ class: `sae-button${look}`, "data-testid": id }, name);
      node.addEventListener("click", act);
      return node;
    };
    return h(
      "footer",
      {},
      h(
        "div",
        {},
        action("Reset Defaults", "settings-reset-defaults", () => this.send({ cmd: "settings-reset" })),
        h(
          "div",
          { class: "sae-actions" },
          action("Cancel", "settings-cancel", () => this.send({ cmd: "close" })),
          action("Save", "settings-save", () => this.save(), " sae-primary"),
        ),
      ),
    );
  }

  // The note types are asked for once: they may take a while in a large collection, and the first frame can't wait.
  private askNoteTypes(): void {
    if (this.asked) return;
    this.asked = true;
    this.send({ cmd: "note-types" });
  }

  private triggersPanel(): HTMLElement {
    this.askNoteTypes();
    this.triggers = new TriggersTab(this.config, this.noteTypes);
    return this.triggers.node;
  }

  private save(): void {
    this.error.remove();
    settleRules(this.config);
    this.send({ cmd: "settings-save", config: this.config });
  }
}
