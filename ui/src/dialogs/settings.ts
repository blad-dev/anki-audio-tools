// The Settings window (F-SET-01): its frame, tabs and footer. The tabs write into one copy of the config, which Save
// sends to Python; the look and the texts are the original's (settings_ui/src/settings).
import type { DialogCommand, DialogEvent, NoteTypesEvent, SettingsAbout, SettingsConfig, SettingsView, ShowSettingEvent } from "../shared/contracts";
import { button, h } from "../editor/popover";
import { coded } from "./form";
import { DiagnosticsTab, resources } from "./settings-diagnostics";
import { General } from "./settings-general";
import { PresetsTab } from "./settings-presets";
import { ShortcutsTab } from "./settings-shortcuts";
import { TriggersTab, settleRules } from "./settings-triggers";
import { t } from "../shared/t";

const POINTED_MS = 3500;

interface Tab {
  name: string;
  testId: string;
  panel: () => HTMLElement;
}

export class SettingsDialog {
  private config: SettingsConfig;
  private panel = h("section", { class: "sae-tab-panel", role: "tabpanel" });
  private error = h("p", { class: "sae-error", role: "alert", "data-testid": "save-error" });
  private tabs: HTMLElement;
  private asked = false;
  private noteTypes: NoteTypesEvent["note_types"] | undefined;
  private triggers: TriggersTab | undefined;
  private diagnostics: DiagnosticsTab | undefined; // made when it is first looked at (P10), then kept
  private about: SettingsAbout;
  private meta: HTMLElement;
  private resources: HTMLElement | undefined;
  private before: string; // the settings as they are saved
  private unsaved = false;
  private sent = ""; // what the last Save or Apply sent
  private general: General | null = null;
  private pointed = ""; // the test id of a setting to point at, once its card is there
  // Python looks for the original once the window is there, and says so each time it sends the settings.
  private imports = button({ class: "sae-button", hidden: "", title: t`Take over the settings, presets, triggers and undo history of Anki Audio Quick Editor`, "data-testid": "settings-import" }, t`Import old settings…`);
  private apply = button({ class: "sae-button", disabled: "", title: t`Save the changes and keep this window open`, "data-testid": "settings-apply" }, t`Apply`);

  constructor(
    root: HTMLElement,
    view: SettingsView,
    private send: (command: DialogCommand) => void,
    changes: Partial<SettingsConfig> = {},
  ) {
    this.before = JSON.stringify(view.config);
    this.config = { ...view.config, ...changes };
    this.about = view.about;
    this.meta = h("div", { class: "sae-hero-meta" }, h("div", { class: "sae-version" }, `v${view.about.version}`));
    const tabs: Tab[] = [
      { name: t`General`, testId: "general", panel: () => (this.general = new General(this.config, this.savedSize(), () => this.cardsShown())).node },
      { name: t`Presets`, testId: "presets", panel: () => new PresetsTab(this.config).node },
      { name: t`Triggers`, testId: "triggers", panel: () => this.triggersPanel() },
      { name: t`Shortcuts`, testId: "shortcuts", panel: () => new ShortcutsTab(this.config, view.shortcuts as Record<string, string>).node },
      { name: t`Diagnostics & About`, testId: "diagnostics", panel: () => this.diagnosticsPanel() },
    ];
    this.tabs = h("div", { class: "sae-tabs", role: "tablist", "aria-label": t`Settings sections` }, ...tabs.map((tab) => this.tab(tab)));
    const page = h(
      "div",
      { class: "sae-controls sae-settings" },
      h(
        "header",
        { class: "sae-hero" },
        h(
          "div",
          {},
          h("p", { class: "sae-eyebrow" }, t`Snappy Audio Editor`),
          h("h1", {}, t`Snappy Audio Editor Settings`),
          h("p", { class: "sae-summary" }, t`Tune quick inline audio edits while keeping original Anki media untouched.`),
        ),
        this.meta,
      ),
      this.tabs,
      this.panel,
      this.footer(),
    );
    this.apply.addEventListener("click", () => this.save(true));
    this.imports.addEventListener("click", () => this.send({ cmd: "settings-import" }));
    // After whatever control it was has written its value.
    for (const type of ["input", "change", "click", "keydown", "pointerup"]) page.addEventListener(type, () => this.compare());
    // Sent again after a default was saved in an editor: the user stays on the tab they are reading.
    const reading = root.querySelector<HTMLElement>('.sae-tab[aria-selected="true"]')?.dataset.testid;
    root.replaceChildren(page);
    const tab = reading && this.tabs.querySelector<HTMLElement>(`[data-testid="${reading}"]`);
    (tab || (this.tabs.firstElementChild as HTMLElement)).click();
    this.compare();
  }

  /** What the user changed here and has not saved: a window that is sent new values keeps it. */
  changes(): Partial<SettingsConfig> {
    const before = JSON.parse(this.before) as SettingsConfig;
    const changed = Object.entries(this.config).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key as keyof SettingsConfig]));
    return Object.fromEntries(changed);
  }

  reason(): string {
    return "";
  }

  receive(event: DialogEvent): void {
    if (event.type === "note-types") {
      this.noteTypes = event.note_types;
      if (this.triggers?.node.isConnected) this.triggers.know(this.noteTypes);
    }
    if (event.type === "settings-applied") {
      this.before = this.sent;
      this.compare();
      this.general?.resized(this.savedSize());
    }
    if (event.type === "show-setting") this.showSetting(event);
    if (event.type === "original-found") this.imports.hidden = false;
    if (event.type === "engine-status") this.about.engine_status = event.text;
    this.diagnostics?.receive(event);
    if (event.type !== "settings-error") return;
    this.error.replaceChildren(...coded(event.code, event.text));
    this.tabs.before(this.error);
    this.error.scrollIntoView?.({ block: "nearest" });
  }

  // It was changed elsewhere, so there is nothing to save about it.
  private showSetting({ setting, value }: ShowSettingEvent): void {
    this.before = JSON.stringify({ ...JSON.parse(this.before), [setting]: value });
    this.config[setting] = value;
    this.pointed = setting.replaceAll("_", "-");
    (this.tabs.firstElementChild as HTMLElement).click();
    this.compare();
  }

  private cardsShown(): void {
    this.askNoteTypes();
    const box = this.pointed && this.panel.querySelector<HTMLElement>(`[data-testid="${this.pointed}"]`);
    if (!box) return;
    this.pointed = "";
    const line = box.closest("label")!;
    line.scrollIntoView?.({ block: "center" });
    box.focus({ preventScroll: true });
    line.classList.add("sae-pointed");
    setTimeout(() => line.classList.remove("sae-pointed"), POINTED_MS);
  }

  private tab({ name, testId, panel }: Tab): HTMLElement {
    const node = button({ class: "sae-tab", role: "tab", "data-testid": `settings-tab-${testId}` }, name);
    node.addEventListener("click", () => {
      for (const other of this.tabs.children) other.setAttribute("aria-selected", String(other === node));
      this.resources?.remove();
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
        h("div", { class: "sae-actions" }, action(t`Reset Defaults`, "settings-reset-defaults", () => this.send({ cmd: "settings-reset" })), this.imports),
        h(
          "div",
          { class: "sae-actions" },
          action(t`Cancel`, "settings-cancel", () => this.send({ cmd: "close" })),
          this.apply,
          action(t`Save`, "settings-save", () => this.save(), " sae-primary"),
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

  private diagnosticsPanel(): HTMLElement {
    this.diagnostics ??= new DiagnosticsTab(this.config, this.about, this.send);
    this.meta.append((this.resources ??= resources()));
    return this.diagnostics.node;
  }

  // Python asks before it closes the window over unsaved changes (SPEC C25).
  private compare(): void {
    const unsaved = JSON.stringify(this.config) !== this.before;
    this.apply.disabled = !unsaved;
    this.imports.disabled = unsaved; // it replaces what the window shows
    if (unsaved !== this.unsaved) this.send({ cmd: "settings-changed", unsaved: (this.unsaved = unsaved) });
  }

  private savedSize(): number {
    return (JSON.parse(this.before) as SettingsConfig).interface_size_percent;
  }

  save(apply = false): void {
    this.error.remove();
    settleRules(this.config);
    this.sent = JSON.stringify(this.config);
    this.send({ cmd: "settings-save", config: this.config, ...(apply && { apply }) });
  }
}
