// Settings, General: a card for each toolbar button, with whether it shows and its own settings (F-SET-02). The look
// and the texts are the original's (settings_ui/src/settings).
import { type SettingsConfig, TOOLBAR_COMMAND_VALUES, type ToolbarCommand } from "../shared/contracts";
import { BUTTONS } from "../editor/buttons";
import { DROPOUTS, GRAPH_CHOICES, GRAPH_TEXT, clampDropouts } from "../editor/graph-options";
import { icon } from "../editor/icons";
import { FORMATS, HUM_MODES, SHARE_TARGETS } from "../editor/options";
import { button, h } from "../editor/popover";
import { REGION_BUTTONS } from "../editor/region-buttons";
import { BUTTON_TITLES } from "../editor/titles";
import { type RegionOp, formatLabel } from "../editor/shared";
import { type RowButton, createTemplate } from "../editor/toolbar";
import { asset } from "./assets";
import { check, choices, decorated, labelled, number, type NumberOptions, select } from "./form";
import { AUDIO_LINES, MIC } from "./icons";
import { compressFields, denoiseFields, pauseFields } from "./quick-fields";
import { t } from "../shared/t";

const IDS = { choice: "", advanced: "settings-" };
const PRESET = t`Run a sequence of actions, a preset. To edit presets, go to Settings -> Presets and save the chain of actions you often apply to audio.`;
const SHOW = t`Show this toolbar item in the editor.`;
const SHOW_PANEL = t`Show this toolbar panel in the editor.`;
const ICON = t`Show this toolbar item as an icon instead of text.`;
const SHIFT = t`Two small buttons allow you to jump from marker to marker, so that you can repeat words more easily.`;
const HIDDEN = t`Settings remain available from Tools -> Snappy Audio Editor -> Settings.`;
const PICTURE = t`Illustration showing the hidden Settings button`;
const CONFIG_IDS: Partial<Record<ToolbarCommand, string>> = {
  graph: "aqe:analyze",
  denoise: "aqe:denoise-standard",
  "chorusing-back": "aqe:chorusing-next",
  "chorusing-forward": "aqe:chorusing-previous",
};
const configId = (command: ToolbarCommand): string => CONFIG_IDS[command] ?? `aqe:${command}`;
const slug = (command: ToolbarCommand): string => (command === "graph" ? "graph" : configId(command).slice(4));

interface Item {
  command: ToolbarCommand;
  label: string;
  description: string;
  icon: string;
}

const item = (command: ToolbarCommand, description = ""): Item => {
  if (command === "copy-selection" || command === "delete-selection" || command === "delete-rest") {
    const [label, title, shapes] = REGION_BUTTONS[command];
    return { command, label, description: title, icon: shapes };
  }
  const [label, name] = BUTTONS[command];
  const title = BUTTON_TITLES[command];
  return { command, label, description: description || title, icon: icon(name) };
};

interface Card extends Item {
  slug: string;
  demo?: string;
  group?: { items: Item[]; together: boolean }; // together: its buttons show or hide as one
}

const single = (command: ToolbarCommand, description = "", demo = ""): Card => ({ ...item(command, description), slug: slug(command), ...(demo && { demo }) });
const CARDS: readonly Card[] = [
  single("play"),
  single("graph"),
  single("show-file"),
  single("share"),
  single("copy-file"),
  single("preset", PRESET),
  single("denoise", t`Removes noise and sometimes background music.`),
  single("remove-pauses", "", "demo-shorten-pauses.webm"),
  single("slower"),
  single("faster"),
  single("volume-down"),
  single("volume-up"),
  single("loudness"),
  {
    ...item("chorusing-back", t`Move the selected region between practice markers.`),
    label: t`Markers`,
    slug: "chorusing",
    demo: "demo-chorusing.webm",
    group: { items: [item("chorusing-back"), item("chorusing-forward")], together: false },
  },
  {
    ...item("record-voice", t`Record your voice for the current graph, then play, share, or show your latest recording.`),
    label: t`Record / Play yours`,
    slug: "record-play-yours",
    group: { items: [item("record-voice"), item("play-recording"), item("share-recording"), item("show-recording-file")], together: true },
  },
  single("pitch-hum"),
  single("convert"),
  single("reduce-size"),
  single("copy-selection"),
  single("delete-selection"),
  single("delete-rest"),
  single("undo"),
  single("redo"),
  single("settings"),
];

type NumberKey = "speed_step" | "min_speed" | "max_speed" | "volume_step_db" | "min_volume_db" | "max_volume_db" | "editor_history_size" | "repeat_pause_seconds" | "playback_speed_percent" | "chorusing_auto_advance_repeats" | "voice_recording_countdown_seconds" | "recording_reminder_minutes" | "recording_stop_minutes" | "recording_reminder_again_minutes" | "graph_connect_short_dropouts_ms";
type SwitchKey = "enable_reviewer_editor" | "batch_warn_before_replacing" | "repeat_playback_by_default" | "chorusing_auto_advance_by_default" | "compare_after_recording" | "recording_reminder" | "selection_marker_shift_buttons_enabled" | "show_graph_by_default" | "play_on_open" | "deep_filter_post_filter";

// The cards that fill the window at its first frame (P10): the others, far below its edge, follow right after it.
const FIRST = 1;
// The preview comes with those others. Until then its place is kept: the height it has with the buttons shown at first.
const ROOM = "91px";

const testId = (key: string): string => key.replaceAll("_", "-");

export class General {
  readonly node: HTMLElement;
  private readonly toolbar = h("div", { class: "sae-preview", "data-testid": "toolbar-preview", inert: "" });
  private inputs = new Map<string, HTMLInputElement[]>(); // a setting's fields: two cards may share one

  /** ``size`` is the window's own, in percent; ``shown`` runs once all of it is there. */
  constructor(
    private config: SettingsConfig,
    private size: number,
    shown: () => void,
  ) {
    this.toolbar.style.minHeight = ROOM;
    const cards = h("div", { "data-testid": "toolbar-visibility-buttons" }, ...CARDS.slice(0, FIRST).map((card) => this.card(card)));
    const [language, addLanguages] = languageField(config);
    // In the second frame's callback: the first one is on the screen by then.
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (!cards.isConnected) return; // closed, or another tab opened, before that frame
        cards.append(...CARDS.slice(FIRST).map((card) => this.card(card)));
        cards.after(batchCard(config, this.toggle("batch_warn_before_replacing", t`Warn before a batch replaces the content of a field`)));
        addLanguages();
        this.preview();
        this.toolbar.style.minHeight = "";
        shown();
      }),
    );
    this.node = h(
      "div",
      { class: "sae-stack" },
      h("h2", {}, t`General`),
      h("div", { class: "sae-cells sae-looks" }, language, this.sizeField()),
      h(
        "section",
        { class: "sae-section", "aria-labelledby": "toolbar-visibility-title" },
        h(
          "div",
          { class: "sae-section-header" },
          h("h3", { id: "toolbar-visibility-title" }, t`Editor toolbar buttons`),
          h("p", {}, t`Choose which quick editor buttons are shown beside audio fields.`),
        ),
        this.toggle("enable_reviewer_editor", t`Show editor controls while reviewing`),
        this.toolbar,
        cards,
      ),
    );
  }

  /** The window has a new size, which was just saved; another one may be chosen by now. */
  resized(size: number): void {
    this.size = size;
    this.showSize();
  }

  // The preview is in a page that has a size of its own.
  private showSize(): void {
    this.toolbar.style.setProperty("--sae-size", String(this.config.interface_size_percent / this.size));
  }

  // Anki's own "User interface size" enlarges everything; this one only what is ours (SPEC C21).
  private sizeField(): HTMLElement {
    const { config } = this;
    const [min, max] = [80, 200];
    const input = h("input", { type: "range", min: String(min), max: String(max), step: "5", "aria-label": t`Text size`, "data-testid": "size-slider" });
    const set = (percent: number): void => {
      config.interface_size_percent = Math.round(percent);
      this.showSize();
    };
    const control = number(config.interface_size_percent, { range: [min, max], step: 5, unit: "%", testId: "size", whole: true }, (percent) => {
      set(percent);
      input.value = String(percent);
    });
    const typed = control.querySelector("input")!;
    typed.setAttribute("aria-label", t`Text size`); // the label names only the slider
    input.value = typed.value;
    input.addEventListener("input", () => {
      typed.value = input.value;
      set(input.valueAsNumber);
    });
    this.showSize();
    const field = labelled(t`Text size`, h("span", { class: "sae-size" }, input, control));
    field.append(h("span", { class: "sae-note" }, t`Of the toolbar, its menus and these windows. For all of Anki: its Preferences, Appearance, User interface size.`));
    return field;
  }

  private shows(command: ToolbarCommand): boolean {
    return this.config.visible_editor_buttons.includes(configId(command));
  }

  private setShown(commands: readonly ToolbarCommand[], shown: boolean): void {
    const ids = commands.map(configId);
    const others = this.config.visible_editor_buttons.filter((id) => !ids.includes(id));
    this.config.visible_editor_buttons = shown ? [...others, ...ids] : others;
    this.preview();
  }

  // The toolbar as it will be, which stays in sight above the cards.
  private preview(): void {
    const shown = TOOLBAR_COMMAND_VALUES.filter((command) => this.shows(command) && (command !== "preset" || this.config.audio_processing_presets.length > 0));
    const asIcon = (command: ToolbarCommand): boolean => this.config.editor_button_modes[configId(command)] === "icon";
    const row = shown.flatMap((command) => (command in BUTTONS ? [{ command, mode: asIcon(command) ? "icon" : "text" } as RowButton] : []));
    const cuts = shown.flatMap((command) => {
      if (!(command in REGION_BUTTONS)) return [];
      const [label, , drawing] = REGION_BUTTONS[command as RegionOp];
      const node = button({ class: "sae-button", "aria-label": label }, asIcon(command) ? "" : label);
      if (asIcon(command)) node.innerHTML = drawing;
      return [node];
    });
    const bar = createTemplate(row).content.firstElementChild!;
    bar.classList.replace("sae-controls", "sae-preview-bar");
    for (const node of bar.querySelectorAll(".sae-help,.sae-status,[data-sae-split=file]")) node.remove();
    for (const node of bar.querySelectorAll<HTMLButtonElement>("button")) node.disabled = false;
    if (cuts.length) bar.append(h("span", { class: "sae-panel" }, h("span", {}, t`Selected region`), ...cuts));
    if (!bar.childElementCount) bar.append(t`No buttons`);
    this.toolbar.replaceChildren(bar);
  }

  private card(card: Card): HTMLElement {
    const id = `button-settings-${card.slug}`;
    const items = card.group?.items ?? [card];
    const commands = items.map(({ command }) => command);
    const title = h(
      "div",
      { class: "sae-card-title", ...(card.demo && { title: card.description, "data-sae-demo": card.demo }) },
      drawn(card.icon),
      h("div", {}, h("h4", {}, card.label), h("p", { "data-testid": `${id}-description` }, card.description)),
    );
    const body = h("div", { class: "sae-card-body" });
    const node = h("section", { class: "sae-card", "data-testid": id });
    // With nothing more to set, a card is one line.
    const fill = (): void => {
      const fields = this.fields(card.command);
      body.replaceChildren(...fields);
      body.hidden = !fields.length;
      node.classList.toggle("sae-bare", !fields.length && !card.group);
    };
    const rows = card.group && h("div", { class: "sae-panel-rows", "data-testid": `${id}-panel-controls` });
    const showing = (): boolean => commands.some((command) => this.shows(command));
    const show = check(card.group ? t`Show panel` : t`Show`, `${id}-visibility-show`, showing(), card.group ? SHOW_PANEL : SHOW, (shown) => {
      this.setShown(commands, shown);
      fillRows();
      if (card.command === "settings") fill();
    }, card.label);
    const fillRows = (): void => {
      if (!rows) return;
      rows.replaceChildren(
        ...items.map((one) => {
          const own = `button-settings-${slug(one.command)}`;
          const controls = h("span", { class: "sae-card-controls" }, this.mode(one.command, own, one.label));
          if (!card.group!.together) {
            const each = check(t`Show`, `${own}-visibility-show`, this.shows(one.command), SHOW, (shown) => {
              this.setShown([one.command], shown);
              show.querySelector("input")!.checked = showing();
            }, one.label);
            controls.prepend(each);
          }
          const name = h("span", { class: "sae-row-name" }, drawn(one.icon), h("span", {}, one.label));
          return h("div", { class: "sae-panel-row", "data-testid": `${own}-row` }, h("span", { class: "sae-row-copy" }, name, h("span", { class: "sae-row-about" }, one.description)), controls);
        }),
      );
    };
    fillRows();
    fill();
    node.append(h("header", {}, title, h("span", { class: "sae-card-controls" }, show, rows ? null : this.mode(card.command, id, card.label))), ...(rows ? [rows] : []), body);
    return node;
  }

  private mode(command: ToolbarCommand, id: string, name: string): HTMLElement {
    const key = configId(command);
    return check(t`Icon`, `${id}-mode-icon`, this.config.editor_button_modes[key] === "icon", ICON, (icons) => {
      this.config.editor_button_modes = { ...this.config.editor_button_modes, [key]: icons ? "icon" : "text" };
      this.preview();
    }, name);
  }

  private fields(command: ToolbarCommand): HTMLElement[] {
    const { config } = this;
    switch (command) {
      case "play":
        return [
          this.number("playback_speed_percent", t`Playback speed`, { range: [7, 1600], step: 1, unit: "%" }),
          this.toggle("play_on_open", t`Play the sounds when a card is opened in the browser`),
          this.toggle("repeat_playback_by_default", t`Repeat playback by default`),
          this.number("repeat_pause_seconds", t`Pause between repeats (s)`, { range: [0, 10], step: 0.1, unit: "s" }),
          this.toggle("chorusing_auto_advance_by_default", t`Auto-advance chorusing by default`),
          this.number("chorusing_auto_advance_repeats", t`Chorusing repeats before auto-advance`, { range: [1, 20], step: 1, unit: "x" }),
        ];
      case "graph": {
        const shift = this.toggle("selection_marker_shift_buttons_enabled", t`Show right/left buttons near cursor`);
        shift.title = SHIFT;
        shift.dataset.saeDemo = "demo-marker-shift.webm";
        return [shift, this.toggle("show_graph_by_default", t`Show graph by default`), graphFields(config)];
      }
      case "record-voice": {
        const field = this.number("voice_recording_countdown_seconds", t`Voice recording countdown (s)`, { range: [0, 10], step: 1, unit: "s" });
        field.append(h("span", { class: "sae-note" }, t`Shows a countdown after you click the Record button.`));
        const after = choices(t`Recordings when you leave a note`, "recordings-after-note", AFTER_NOTE, config.recordings_after_note, (value) => (config.recordings_after_note = value));
        after.append(h("span", { class: "sae-note" }, t`The trash is Anki's: Tools, Check Media brings files back. A recording that a note uses always stays.`));
        const minutes = { range: [1, 120], step: 1, unit: "min" } as const;
        const last = this.number("recording_reminder_again_minutes", t`If you are, ask again after`, minutes);
        last.append(h("span", { class: "sae-note" }, t`For a recording you may have forgotten. What it has recorded until then stays.`));
        return [
          field,
          this.toggle("compare_after_recording", t`Play the speaker and then you after each recording`),
          after,
          this.toggle("recording_reminder", t`Ask during a long recording whether you are still using it`),
          this.number("recording_reminder_minutes", t`Ask for the first time after`, minutes),
          this.number("recording_stop_minutes", t`Without an answer, stop after another`, minutes),
          last,
        ];
      }
      case "share":
        return [
          choices(
            t`Default share target`,
            "share-target",
            [...SHARE_TARGETS].reverse(),
            config.share_target,
            (value) => (config.share_target = value),
          ),
        ];
      case "convert": {
        const formats = (["source", ...FORMATS.map(([format]) => format)] as const).map((format) => [format, formatLabel(format), ""] as const);
        return [decorated(choices(t`Default convert format`, "output-format", formats, config.output_format, (value) => (config.output_format = value)), icon("file-audio"))];
      }
      case "reduce-size": {
        const { level, details } = compressFields(config, IDS);
        return [level, details];
      }
      case "remove-pauses": {
        const { level, detector, details } = pauseFields(config, IDS);
        return [detector, level, details];
      }
      case "denoise": {
        const { algorithm, limit } = denoiseFields(config, IDS, t`Default denoise algorithm`);
        return [algorithm, limit, this.toggle("deep_filter_post_filter", t`Use DeepFilterNet post-filter`)];
      }
      case "pitch-hum":
        return [
          choices(
            t`Default pitch hum mode`,
            "pitch-hum-mode",
            HUM_MODES,
            config.pitch_hum_mode,
            (value) => (config.pitch_hum_mode = value),
          ),
        ];
      case "slower":
      case "faster": {
        const slower = command === "slower";
        const step = this.number("speed_step", t`Speed factor`, { range: [1.01, 5], step: 0.01, unit: "x", before: true });
        step.title = slower ? t`How many times slower should the audio become?` : t`How many times faster should the audio become?`;
        return [step, this.number(slower ? "min_speed" : "max_speed", slower ? t`Min speed` : t`Max speed`, { range: [0.2, 5], step: 0.05, unit: "x", before: true })];
      }
      case "volume-down":
        return [
          this.number("volume_step_db", t`Volume step (dB)`, { range: [1, 40], step: 0.5, unit: "dB" }),
          this.number("min_volume_db", t`Min volume (dB)`, { range: [-40, 40], step: 0.5, unit: "dB" }),
        ];
      case "volume-up":
        return [this.number("max_volume_db", t`Max volume (dB)`, { range: [-40, 40], step: 0.5, unit: "dB" })];
      case "undo":
      case "redo":
        return [this.number("editor_history_size", t`Undo/redo history entries`, { range: [1, 100], step: 1 })];
      case "settings":
        return this.shows("settings") ? [] : [hiddenWarning()];
      default:
        return [];
    }
  }

  private toggle(key: SwitchKey, name: string): HTMLElement {
    return check(name, testId(key), this.config[key], "", (value) => (this.config[key] = value));
  }

  private number(key: NumberKey, name: string, options: NumberOptions): HTMLElement {
    const twins = this.inputs.get(key) ?? [];
    const control = number(this.config[key], { ...options, testId: testId(key) }, (value) => {
      Object.assign(this.config, { [key]: value });
      for (const twin of twins) if (twin !== input) twin.value = String(value);
    });
    const input = control.querySelector("input")!;
    this.inputs.set(key, twins);
    twins.push(input);
    return labelled(name, control);
  }
}

// The original has no such setting: it follows Anki (SPEC C15). Each language has its own name for itself.
const LANGUAGES = [
  ["", t`Like Anki`],
  ["en", "English"],
  ["de", "Deutsch"],
  ["ja", "日本語"],
  ["ru", "Русский"],
  ["vi", "Tiếng Việt"],
  ["zh_CN", "简体中文"],
  ["zh_TW", "繁體中文"],
] as const;

/** The field, and what adds the other languages: measuring their names takes several fonts, 3 ms of the first frame. */
function languageField(config: SettingsConfig): [HTMLElement, () => void] {
  const list = select(t`Language`, "language", LANGUAGES.filter(([value]) => value === config.language), config.language);
  const fill = (): void => {
    list.replaceChildren(...LANGUAGES.map(([value, name]) => new Option(name, value)));
    list.value = config.language;
  };
  list.addEventListener("change", () => (config.language = list.value as SettingsConfig["language"]));
  const field = labelled(t`Language`, list);
  field.append(h("span", { class: "sae-note" }, t`Takes effect when Anki is started again.`));
  return [field, fill];
}

// SPEC C30: what becomes of the user's recordings on a note they have left.
const AFTER_NOTE = [
  ["ask", t`Ask`, ""],
  ["trash", t`Move to trash`, ""],
  ["keep", t`Keep`, ""],
] as const;

// Batch and Export have no toolbar button; the original had no such setting (owner, 2026-12-23).
const FILES_AT_ONCE = [
  [0, t`Auto`, ""],
  [1, "1", ""],
  [2, "2", ""],
  [4, "4", ""],
  [8, "8", ""],
] as const;

function batchCard(config: SettingsConfig, warn: HTMLElement): HTMLElement {
  const field = choices(t`Files at the same time`, "batch-files-at-once", FILES_AT_ONCE, config.batch_files_at_once, (value) => (config.batch_files_at_once = value));
  field.append(h("span", { class: "sae-note" }, t`Auto uses half of the processor cores, at most 4. More files at the same time can be faster, but need more memory and can slow down the computer.`));
  const title = h("div", { class: "sae-card-title" }, h("div", {}, h("h4", {}, t`Batch and Export`), h("p", {}, t`How Batch and Export work.`)));
  return h("section", { class: "sae-card", "data-testid": "batch-settings" }, h("header", {}, title), h("div", { class: "sae-card-body" }, field, warn));
}

const drawn = (markup: string): HTMLElement => {
  const node = h("span", { class: "sae-drawn" });
  node.innerHTML = markup;
  return node;
};

// The graph's settings, in the original's order here, with its icons.
const GRAPH_ICONS: Readonly<Record<(typeof GRAPH_CHOICES)[number]["key"], string>> = {
  graph_voice_range: AUDIO_LINES,
  graph_recording_condition: MIC,
  graph_smoothness: AUDIO_LINES,
  graph_voice_lock: icon("chart-line"),
};
const GRAPH_ORDER = ["graph_voice_range", "graph_recording_condition", "graph_smoothness", DROPOUTS.key, "graph_voice_lock"] as const;

function graphFields(config: SettingsConfig): HTMLElement {
  return h(
    "div",
    { class: "sae-cells" },
    ...GRAPH_ORDER.map((key) => {
      if (key === DROPOUTS.key) {
        const input = number(config[key], { range: [DROPOUTS.min, DROPOUTS.max], step: DROPOUTS.step, unit: "ms", testId: testId(key) }, (value) => (config[DROPOUTS.key] = clampDropouts(value)));
        return decorated(labelled(t`Connect holes in graph shorter than (ms)`, input), icon("chart-line"), GRAPH_TEXT.connectNote);
      }
      const choice = GRAPH_CHOICES.find((one) => one.key === key)!;
      const name = key === "graph_smoothness" ? t`Graph smoothness` : choice.title;
      const group = choices<string>(name, testId(key), choice.options, config[key], (value) => Object.assign(config, { [key]: value }));
      return decorated(group, GRAPH_ICONS[key], choice.note);
    }),
  );
}

function hiddenWarning(): HTMLElement {
  const picture = (attributes: Record<string, string>): HTMLElement => h("img", { src: asset("settings-hidden-warning.jpg"), alt: PICTURE, ...attributes });
  const thumbnail = button(
    { class: "sae-thumbnail", "data-testid": "settings-hidden-warning-thumbnail" },
    picture({ "data-testid": "settings-hidden-warning-thumbnail-image" }),
  );
  const node = h(
    "aside",
    { class: "sae-warning", role: "alert", "data-testid": "settings-hidden-warning" },
    h("div", {}, h("strong", {}, t`Settings button hidden`), h("p", {}, HIDDEN)),
    thumbnail,
  );
  const large = picture({ class: "sae-warning-picture", "data-testid": "settings-hidden-warning-expanded-image" });
  const set = (expanded: boolean): void => {
    thumbnail.setAttribute("aria-expanded", String(expanded));
    thumbnail.setAttribute("aria-label", expanded ? t`Collapse hidden Settings warning image` : t`Expand hidden Settings warning image`);
    if (expanded) node.append(large);
    else large.remove();
  };
  thumbnail.addEventListener("click", () => set(!large.isConnected));
  set(false);
  return node;
}
