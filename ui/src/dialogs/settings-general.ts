// Settings, General: a card for each toolbar button, with whether it shows and its own settings (F-SET-02). The look
// and the texts are the original's (settings_ui/src/settings).
import type { SettingsConfig, ToolbarCommand } from "../shared/contracts";
import { BUTTONS } from "../editor/buttons";
import { DROPOUTS, GRAPH_CHOICES, GRAPH_TEXT, clampDropouts } from "../editor/graph";
import { icon } from "../editor/icons";
import { FORMATS, HUM_MODES, SHARE_TARGETS } from "../editor/options";
import { button, h } from "../editor/popover";
import { REGION_BUTTONS } from "../editor/region-buttons";
import { formatLabel } from "../editor/shared";
import { asset } from "./assets";
import { check, choices, decorated, labelled, number, type NumberOptions } from "./form";
import { AUDIO_LINES, MIC } from "./icons";
import { compressFields, denoiseFields, pauseFields } from "./quick-fields";

const IDS = { choice: "", advanced: "settings-" };
const PRESET = "Run a sequence of actions, a preset. To edit presets, go to Settings -> Presets and save the chain of actions you often apply to audio.";
const SHOW = "Show this toolbar item in the editor.";
const SHOW_PANEL = "Show this toolbar panel in the editor.";
const ICON = "Show this toolbar item as an icon instead of text.";
const SHIFT = "Two small buttons allow you to jump from marker to marker, so that you can repeat words more easily.";
const HIDDEN = "Settings remain available from Tools -> Snappy Audio Editor -> Settings.";
const PICTURE = "Illustration showing the hidden Settings button";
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
  if (command === "delete-selection" || command === "delete-rest") {
    const [label, title, shapes] = REGION_BUTTONS[command];
    return { command, label, description: title, icon: shapes };
  }
  const [label, title, name] = BUTTONS[command];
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
  single("preset", PRESET),
  single("denoise", "Removes noise and sometimes background music."),
  single("remove-pauses", "", "demo-shorten-pauses.gif"),
  single("slower"),
  single("faster"),
  single("volume-down"),
  single("volume-up"),
  {
    ...item("chorusing-back", "Move the selected region between practice markers."),
    label: "Markers",
    slug: "chorusing",
    demo: "demo-chorusing.gif",
    group: { items: [item("chorusing-back"), item("chorusing-forward")], together: false },
  },
  {
    ...item("record-voice", "Record your voice for the current graph, then play, share, or show your latest recording."),
    label: "Record / Play yours",
    slug: "record-play-yours",
    group: { items: [item("record-voice"), item("play-recording"), item("share-recording"), item("show-recording-file")], together: true },
  },
  single("pitch-hum"),
  single("convert"),
  single("reduce-size"),
  single("delete-selection"),
  single("delete-rest"),
  single("undo"),
  single("redo"),
  single("settings"),
];

type NumberKey = "speed_step" | "min_speed" | "max_speed" | "volume_step_db" | "min_volume_db" | "max_volume_db" | "editor_history_size" | "repeat_pause_seconds" | "chorusing_auto_advance_repeats" | "voice_recording_countdown_seconds" | "graph_connect_short_dropouts_ms";
type SwitchKey = "enable_reviewer_editor" | "repeat_playback_by_default" | "chorusing_auto_advance_by_default" | "selection_marker_shift_buttons_enabled" | "show_graph_by_default" | "deep_filter_post_filter";

// The cards that fill the window at its first frame (P10): the others, far below its edge, follow right after it.
const FIRST = 2;

const testId = (key: string): string => key.replaceAll("_", "-");

/** ``shown`` runs once all of it is there. */
export function generalPanel(config: SettingsConfig, shown: () => void): HTMLElement {
  return new General(config, shown).node;
}

class General {
  readonly node: HTMLElement;
  private inputs = new Map<string, HTMLInputElement[]>(); // a setting's fields: two cards may share one

  constructor(
    private config: SettingsConfig,
    shown: () => void,
  ) {
    const cards = h("div", { "data-testid": "toolbar-visibility-buttons" }, ...CARDS.slice(0, FIRST).map((card) => this.card(card)));
    // In the second frame's callback: the first one is on the screen by then.
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (!cards.isConnected) return; // closed, or another tab opened, before that frame
        cards.append(...CARDS.slice(FIRST).map((card) => this.card(card)));
        shown();
      }),
    );
    this.node = h(
      "div",
      { class: "sae-stack" },
      h("h2", {}, "General"),
      h(
        "section",
        { class: "sae-section", "aria-labelledby": "toolbar-visibility-title" },
        h(
          "div",
          { class: "sae-section-header" },
          h("h3", { id: "toolbar-visibility-title" }, "Editor toolbar buttons"),
          h("p", {}, "Choose which quick editor buttons are shown beside audio fields."),
        ),
        this.toggle("enable_reviewer_editor", "Show editor controls while reviewing"),
        cards,
      ),
    );
  }

  private shows(command: ToolbarCommand): boolean {
    return this.config.visible_editor_buttons.includes(configId(command));
  }

  private setShown(commands: readonly ToolbarCommand[], shown: boolean): void {
    const ids = commands.map(configId);
    const others = this.config.visible_editor_buttons.filter((id) => !ids.includes(id));
    this.config.visible_editor_buttons = shown ? [...others, ...ids] : others;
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
    const fill = (): void => {
      const fields = this.fields(card.command);
      body.replaceChildren(...(fields.length ? fields : [h("p", { class: "sae-none" }, "No extra settings")]));
    };
    const rows = card.group && h("div", { class: "sae-panel-rows", "data-testid": `${id}-panel-controls` });
    const showing = (): boolean => commands.some((command) => this.shows(command));
    const show = check(card.group ? "Show panel" : "Show", `${id}-visibility-show`, showing(), card.group ? SHOW_PANEL : SHOW, (shown) => {
      this.setShown(commands, shown);
      fillRows();
      if (card.command === "settings") fill();
    });
    const fillRows = (): void => {
      if (!rows) return;
      rows.replaceChildren(
        ...items.map((one) => {
          const own = `button-settings-${slug(one.command)}`;
          const controls = h("span", { class: "sae-card-controls" }, this.mode(one.command, own));
          if (!card.group!.together) {
            const each = check("Show", `${own}-visibility-show`, this.shows(one.command), SHOW, (shown) => {
              this.setShown([one.command], shown);
              show.querySelector("input")!.checked = showing();
            });
            controls.prepend(each);
          }
          const name = h("span", { class: "sae-row-name" }, drawn(one.icon), h("span", {}, one.label));
          return h("div", { class: "sae-panel-row", "data-testid": `${own}-row` }, h("span", { class: "sae-row-copy" }, name, h("span", { class: "sae-row-about" }, one.description)), controls);
        }),
      );
    };
    fillRows();
    fill();
    return h(
      "section",
      { class: "sae-card", "data-testid": id },
      h("header", {}, title, h("span", { class: "sae-card-controls" }, show, rows ? null : this.mode(card.command, id))),
      rows ?? null,
      rows && !body.querySelector("label,.sae-field") ? null : body,
    );
  }

  private mode(command: ToolbarCommand, id: string): HTMLElement {
    const key = configId(command);
    return check("Icon", `${id}-mode-icon`, this.config.editor_button_modes[key] === "icon", ICON, (icons) => {
      this.config.editor_button_modes = { ...this.config.editor_button_modes, [key]: icons ? "icon" : "text" };
    });
  }

  private fields(command: ToolbarCommand): HTMLElement[] {
    const { config } = this;
    switch (command) {
      case "play":
        return [
          this.toggle("repeat_playback_by_default", "Repeat playback by default"),
          this.number("repeat_pause_seconds", "Pause between repeats (s)", { range: [0, 10], step: 0.1, unit: "s" }),
          this.toggle("chorusing_auto_advance_by_default", "Auto-advance chorusing by default"),
          this.number("chorusing_auto_advance_repeats", "Chorusing repeats before auto-advance", { range: [1, 20], step: 1, unit: "x" }),
        ];
      case "graph": {
        const shift = this.toggle("selection_marker_shift_buttons_enabled", "Show right/left buttons near cursor");
        shift.title = SHIFT;
        shift.dataset.saeDemo = "demo-marker-shift.gif";
        return [shift, this.toggle("show_graph_by_default", "Show graph by default"), graphFields(config, "")];
      }
      case "record-voice": {
        const field = this.number("voice_recording_countdown_seconds", "Voice recording countdown (s)", { range: [0, 10], step: 1, unit: "s" });
        field.append(h("span", { class: "sae-note" }, "Shows a countdown after you click the Record button."));
        return [field];
      }
      case "share":
        return [
          choices(
            "Default share target",
            "share-target",
            [...SHARE_TARGETS].reverse(),
            config.share_target,
            (value) => (config.share_target = value),
          ),
        ];
      case "convert": {
        const formats = (["source", ...FORMATS.map(([format]) => format)] as const).map((format) => [format, formatLabel(format), ""] as const);
        return [decorated(choices("Default convert format", "output-format", formats, config.output_format, (value) => (config.output_format = value)), icon("file-audio"))];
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
        const { algorithm, limit } = denoiseFields(config, IDS, "Default denoise algorithm");
        return [algorithm, limit, this.toggle("deep_filter_post_filter", "Use DeepFilterNet post-filter")];
      }
      case "pitch-hum":
        return [
          choices(
            "Default pitch hum mode",
            "pitch-hum-mode",
            HUM_MODES,
            config.pitch_hum_mode,
            (value) => (config.pitch_hum_mode = value),
          ),
        ];
      case "slower":
      case "faster": {
        const slower = command === "slower";
        const step = this.number("speed_step", "Speed factor", { range: [1.01, 5], step: 0.01, unit: "x", before: true });
        step.title = `How many times ${command} should the audio become?`;
        return [step, this.number(slower ? "min_speed" : "max_speed", slower ? "Min speed" : "Max speed", { range: [0.2, 5], step: 0.05, unit: "x", before: true })];
      }
      case "volume-down":
        return [
          this.number("volume_step_db", "Volume step (dB)", { range: [1, 40], step: 0.5, unit: "dB" }),
          this.number("min_volume_db", "Min volume (dB)", { range: [-40, 40], step: 0.5, unit: "dB" }),
        ];
      case "volume-up":
        return [this.number("max_volume_db", "Max volume (dB)", { range: [-40, 40], step: 0.5, unit: "dB" })];
      case "undo":
      case "redo":
        return [this.number("editor_history_size", "Undo/redo history entries", { range: [1, 100], step: 1 })];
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

const drawn = (markup: string): HTMLElement => {
  const node = h("span", { class: "sae-drawn" });
  node.innerHTML = markup;
  return node;
};

// The graph's settings, in the original's order here, with its icons.
type GraphQuick = Pick<SettingsConfig, (typeof GRAPH_CHOICES)[number]["key"] | (typeof DROPOUTS)["key"]>;
const GRAPH_ICONS: Readonly<Record<(typeof GRAPH_CHOICES)[number]["key"], string>> = {
  graph_voice_range: AUDIO_LINES,
  graph_recording_condition: MIC,
  graph_smoothness: AUDIO_LINES,
  graph_voice_lock: icon("chart-line"),
};
const GRAPH_ORDER = ["graph_voice_range", "graph_recording_condition", "graph_smoothness", DROPOUTS.key, "graph_voice_lock"] as const;

export function graphFields(config: GraphQuick, prefix: string): HTMLElement {
  return h(
    "div",
    { class: "sae-graph-fields" },
    ...GRAPH_ORDER.map((key) => {
      if (key === DROPOUTS.key) {
        const input = number(config[key], { range: [DROPOUTS.min, DROPOUTS.max], step: DROPOUTS.step, unit: "ms", testId: `${prefix}${testId(key)}` }, (value) => (config[DROPOUTS.key] = clampDropouts(value)));
        return decorated(labelled(`${GRAPH_TEXT.connect} shorter than (ms)`, input), icon("chart-line"), GRAPH_TEXT.connectNote);
      }
      const choice = GRAPH_CHOICES.find((one) => one.key === key)!;
      const name = key === "graph_smoothness" ? "Graph smoothness" : choice.title;
      const group = choices<string>(name, `${prefix}${testId(key)}`, choice.options, config[key], (value) => Object.assign(config, { [key]: value }));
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
    h("div", {}, h("strong", {}, "Settings button hidden"), h("p", {}, HIDDEN)),
    thumbnail,
  );
  const large = picture({ class: "sae-warning-picture", "data-testid": "settings-hidden-warning-expanded-image" });
  const set = (expanded: boolean): void => {
    thumbnail.setAttribute("aria-expanded", String(expanded));
    thumbnail.setAttribute("aria-label", `${expanded ? "Collapse" : "Expand"} hidden Settings warning image`);
    if (expanded) node.append(large);
    else large.remove();
  };
  thumbnail.addEventListener("click", () => set(!large.isConnected));
  set(false);
  return node;
}
