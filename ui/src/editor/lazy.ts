// editor-lazy.js: the split buttons' menus and popovers (SPEC §5.3, P12). editor-core.js fetches this file at
// the first menu a page opens (or when the pointer reaches a split toggle) and keeps it for every later note.
// It registers a factory; the runtime hands it a MenuHost, and everything else stays in the runtime.
import type {
  ConvertFormat,
  EditOp,
  QuickKey,
  QuickSettings,
  SizeReductionMode,
  SourceInfoEvent,
} from "../shared/contracts";
import {
  SIZE_REDUCTION_BITRATE_KBPS_RANGE,
  SIZE_REDUCTION_CHANNELS_RANGE,
  SIZE_REDUCTION_LEVELS,
  SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES,
} from "../shared/contracts";
import { seekableCopy } from "./seekable";
import { DROPOUTS, FieldGraph, GRAPH_CHOICES, GRAPH_STYLE, GRAPH_TEXT, clampDropouts } from "./graph";
import { icon } from "./icons";
import {
  type ChoiceKind,
  type FieldControls,
  type GraphState,
  type MenuHost,
  type MenuKind,
  type Menus,
  type MenusFactory,
  type QuickKind,
  QUICK_KEY,
  SHARE_TITLE,
  TITLES,
  compressTitle,
  convertTitle,
  formatLabel,
  isChoice,
  isEdit,
  levelLabel,
} from "./shared";

const TEXT = {
  bitrateHelp: "Sets the MP3 bitrate cap passed as -b:a. The renderer still avoids increasing known source bitrate.",
  sampleRateHelp: "Sets the sample-rate cap passed as -ar. The renderer omits upsampling when the source is already lower.",
  channelsHelp: "Sets the channel cap passed as -ac. Mono saves the most space; stereo preserves left/right separation.",
  sourceInfoLoading: "Loading source info...",
  repeat: "Repeat",
  repeatTitle: "Repeat selected region, or the whole graph when no region is selected.",
  repeatPause: "Pause between repeats",
  saveDefaults: "Promote these settings to default",
  files: "Audio files in this field",
};
const MAX_REPEAT_PAUSE = 10;
const MIN_MENU_HEIGHT = 120; // px; in a window with less room than this beside the button, a menu covers it

// The Convert popover's formats (F-TB-11): the original's labels and descriptions; "source" is the Settings-only
// "Same as source", which converts nothing.
const FORMATS: ReadonlyArray<readonly [ConvertFormat, string]> = [
  ["mp3", "Most portable. Guaranteed to work in AnkiMobile and broadly supported everywhere."],
  ["m4a", "Small modern file with good quality, especially on Apple devices."],
  ["wav", "Uncompressed and large. Best for temporary editing, not daily review media."],
  ["flac", "Lossless and smaller than WAV. Good for archiving, but less portable than MP3."],
];

// Compress Audio (F-TB-12, F-OPS-18): the levels with the original's tooltips, and each level's own caps.
const LEVELS: ReadonlyArray<readonly [SizeReductionMode, string]> = [
  ["gentle", "Keeps stereo and normal sample rates when possible.\nBest when you only need modest savings."],
  ["normal", "Good default for phone review clips.\nUses lower bitrate and mono when safe."],
  ["aggressive", "Smallest files with more audible quality loss.\nUseful for throwaway or very space-constrained decks."],
];
const CAPS = ["size_reduction_bitrate_kbps", "size_reduction_sample_rate_hz", "size_reduction_channels"] as const;
type CapKey = (typeof CAPS)[number];
const COMPRESS_KEYS = ["size_reduction_mode", ...CAPS] as const;
const GRAPH_KEYS: readonly QuickKey[] = [...GRAPH_CHOICES.map((choice) => choice.key), DROPOUTS.key];

// A cap brought into its setting (F-OPS-18): 16–320 kbps, the nearest MP3 sample rate, 1–2 channels.
function clampCap(key: CapKey, raw: number): number {
  const value = Math.round(raw);
  if (key === "size_reduction_sample_rate_hz") {
    return SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.reduce((best, rate) => (Math.abs(rate - value) < Math.abs(best - value) ? rate : best));
  }
  const [low, high] = key === "size_reduction_bitrate_kbps" ? SIZE_REDUCTION_BITRATE_KBPS_RANGE : SIZE_REDUCTION_CHANNELS_RANGE;
  return Math.min(high, Math.max(low, value));
}

// The popovers that pick one value from a list (F-TB-09, F-TB-11): the original's texts. A run button
// does what the split's primary button does.
interface ChoiceSpec {
  key: "output_format" | "share_target" | "size_reduction_mode";
  description: string;
  options: ReadonlyArray<readonly [string, string, string]>; // value, label, tooltip
  run: string;
}
const CHOICES: Readonly<Record<ChoiceKind, ChoiceSpec>> = {
  convert: {
    key: "output_format",
    description: "Converts to a different format.",
    options: FORMATS.map(([format, tooltip]) => [format, formatLabel(format), tooltip] as const),
    run: "Run",
  },
  share: {
    key: "share_target",
    description: "Share this file online. The link will be copied to the clipboard.",
    options: [
      ["catbox", "Catbox", "Permanent public upload while the Catbox service keeps it available.\nUse this when you want a link that should last."],
      ["litterbox", "Litterbox (3 days)", "Temporary public upload that expires after about 3 days.\nUse this for quick sharing when the link does not need to last."],
    ],
    run: "Upload and copy link",
  },
  "reduce-size": {
    key: "size_reduction_mode",
    description: "Compresses to MP3 by reducing bitrate, sample rate, or channels when that is safe.",
    options: LEVELS.map(([mode, tooltip]) => [mode, levelLabel(mode), tooltip] as const),
    run: "Run",
  },
};

// The Speed and Volume popovers (F-TB-16, F-TB-17): the ranges of the original's Settings fields.
interface QuickSpec {
  description: string;
  inputLabel: string;
  min: number;
  max: number;
  step: number;
  presets: readonly number[];
  format: (value: number) => string;
  runs: ReadonlyArray<readonly [EditOp, string]>;
}
const QUICK: Readonly<Record<QuickKind, QuickSpec>> = {
  speed: {
    description: "How much faster or slower to make the audio.",
    inputLabel: "Speed factor",
    min: 1.01,
    max: 5,
    step: 0.01,
    presets: [1.25, 1.5, 2, 3, 5],
    format: (value) => `x${value}`,
    runs: [
      ["slower", "Make slower"],
      ["faster", "Make faster"],
    ],
  },
  volume: {
    description: "How much louder or quieter to make the audio.",
    inputLabel: "Volume step (dB)",
    min: 1,
    max: 40,
    step: 0.5,
    presets: [3, 6, 15, 24, 40],
    format: (value) => `${value} dB`,
    runs: [
      ["volume-down", "Make quieter"],
      ["volume-up", "Make louder"],
    ],
  },
};

function clampQuick(spec: QuickSpec, value: number): number {
  return Math.min(spec.max, Math.max(spec.min, Math.round(value * 100) / 100));
}

const STYLE =
  ".sae-pop-button>svg{display:block}" +
  ".sae-menu{position:fixed;z-index:10000;display:flex;flex-direction:column;min-width:180px;" +
  "max-height:320px;overflow:auto;padding:4px;border:1px solid var(--border,#999);border-radius:4px;" +
  "background:var(--canvas-elevated,var(--canvas,#fff));box-shadow:0 2px 8px rgba(0,0,0,.25)}" +
  ".sae-menu-item{font:inherit;font-size:12px;text-align:left;padding:4px 8px;border:0;border-radius:3px;" +
  "background:transparent;color:var(--fg,inherit);cursor:pointer}" +
  ".sae-menu-item:hover,.sae-menu-item:focus-visible{background:var(--button-hover-bg,rgba(128,128,128,.2))}" +
  '.sae-menu-item[aria-checked="true"]::before{content:"✓ "}.sae-menu-item[aria-checked="false"]::before{content:"   "}' +
  ".sae-menu-field{font-size:12px;padding:4px 8px;white-space:nowrap}.sae-menu-field input{width:4em;margin:0 4px}" +
  ".sae-popover{min-width:240px;gap:6px;padding:8px;font-size:12px}" +
  ".sae-pop-head{display:flex;align-items:center;gap:6px}.sae-pop-head input{width:5em}.sae-pop-head .sae-pop-save{margin-left:auto}" +
  ".sae-pop-desc{margin:0;color:var(--fg-subtle,#666)}.sae-pop-range{display:flex;justify-content:space-between;color:var(--fg-subtle,#666)}" +
  ".sae-pop-row{display:flex;flex-wrap:wrap;gap:4px}" +
  ".sae-advanced summary{cursor:pointer}.sae-advanced .sae-menu-field{justify-content:space-between}.sae-source-info{margin:4px 0}" +
  ".sae-pop-button{font:inherit;font-size:12px;display:inline-flex;align-items:center;padding:2px 8px;border-radius:4px;cursor:pointer;" +
  "border:1px solid var(--border,#999);background:var(--button-bg,transparent);color:var(--fg,inherit)}" +
  '.sae-pop-button[aria-pressed="true"]{background:var(--button-hover-bg,rgba(128,128,128,.25))}' +
  ".sae-graph-pop{max-height:min(520px,80vh);min-width:280px}.sae-graph-pop h4{margin:6px 0 0;font-size:12px}" +
  ".sae-graph-pop .sae-pop-desc{font-size:11px}.sae-graph-pop input[type=range]{width:100%}" +
  GRAPH_STYLE;

interface OpenMenu {
  field: FieldControls;
  kind: MenuKind;
  node: HTMLElement;
}

interface SourceInfo {
  filename: string;
  text: string | null; // null: Python has not answered yet
  error: boolean;
}

class SplitMenus implements Menus {
  private menu: OpenMenu | null = null;
  // The Compress popover's line about each field's current file (F-TB-12); a new mount asks again.
  private info = new WeakMap<FieldControls, SourceInfo>();
  // Each shown graph area; a resize paints it again from its kept series (F-GRA-01).
  private graphs = new Map<FieldControls, FieldGraph>();
  private resized =
    typeof ResizeObserver === "undefined"
      ? null
      : new ResizeObserver((entries) => {
          for (const entry of entries) {
            for (const graph of this.graphs.values()) {
              if (graph.node.contains(entry.target)) graph.draw();
            }
          }
        });

  constructor(private readonly host: MenuHost) {
    // Anki switches its theme by these attributes; the canvas has the old theme's colour until it is painted again.
    const themed = new MutationObserver(() => {
      for (const graph of this.graphs.values()) graph.draw(true);
    });
    for (const node of [document.documentElement, document.body]) {
      themed.observe(node, { attributes: true, attributeFilter: ["class", "data-bs-theme"] });
    }
    document.addEventListener("keydown", (event) => this.onKeyDown(event), true);
    document.addEventListener("change", (event) => this.onChange(event));
    document.addEventListener("input", (event) => this.onInput(event));
    const place = (event: Event) => {
      if (this.menu && !(event.target instanceof Node && this.menu.node.contains(event.target))) this.place();
    };
    document.addEventListener("scroll", place, { capture: true, passive: true });
    window.addEventListener("resize", place, { passive: true });
    const style = document.createElement("style");
    style.textContent = STYLE;
    document.head.appendChild(style);
  }

  isOpen(): boolean {
    return this.menu !== null;
  }

  open(field: FieldControls, kind: MenuKind): void {
    const toggle = field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${kind}"]`);
    if (!toggle) return;
    const node = document.createElement("div");
    node.className = "sae-menu";
    node.setAttribute("role", kind === "speed" || kind === "volume" || kind === "graph" || isChoice(kind) ? "dialog" : "menu");
    node.setAttribute("aria-label", kind === "file" ? TEXT.files : toggle.getAttribute("aria-label") ?? "");
    toggle.after(node);
    toggle.setAttribute("aria-expanded", "true");
    this.menu = { field, kind, node };
    this.fill(this.menu);
    this.place();
    node.querySelector<HTMLElement>("[role^=menuitem],input")?.focus();
  }

  close(refocus: boolean): void {
    const menu = this.menu;
    if (!menu) return;
    this.menu = null;
    menu.node.remove();
    const toggle = this.toggleOf(menu);
    toggle?.setAttribute("aria-expanded", "false");
    if (refocus) toggle?.focus();
  }

  click(event: Event, target: Element | null): boolean {
    const menu = this.menu;
    if (!menu) return false;
    if (target && this.toggleOf(menu)?.contains(target)) return false; // the runtime's toggle closes it
    if (!target || !menu.node.contains(target)) {
      this.close(false);
      return false;
    }
    const button = target.closest<HTMLButtonElement>("button");
    if (!button || !menu.node.contains(button) || button.disabled) return true;
    event.preventDefault();
    const field = menu.field;
    const host = this.host;
    if (button.dataset.saePreset !== undefined) {
      this.setQuick(menu, Number(button.dataset.saePreset), null);
    } else if (button.dataset.saeGraphChoice !== undefined) {
      // A Graph option is the field's own until Draw or Graph uses it (F-GRA-11): it draws nothing itself.
      const [key, value] = button.dataset.saeGraphChoice.split("=");
      host.setLocal(field.ord, key as QuickKey, value as never);
      this.syncGraph(menu);
      this.graphs.get(field)?.syncSettings(host);
    } else if (button.dataset.saeGraphDraw !== undefined) {
      this.close(false);
      host.analyze(field, true);
    } else if (button.dataset.saeChoice !== undefined && isChoice(menu.kind)) {
      const choice = button.dataset.saeChoice;
      if (menu.kind === "reduce-size") {
        const level = SIZE_REDUCTION_LEVELS[choice as SizeReductionMode];
        this.setCompress(field.ord, {
          size_reduction_mode: choice as SizeReductionMode,
          size_reduction_bitrate_kbps: level.bitrate_kbps,
          size_reduction_sample_rate_hz: level.sample_rate_hz,
          size_reduction_channels: level.channels,
        });
      } else {
        host.setLocal(field.ord, CHOICES[menu.kind].key, choice as never);
      }
      host.syncTitles(field);
      this.syncChoice(menu);
    } else if (button.dataset.saeSave !== undefined) {
      const kind = menu.kind;
      const keys: readonly QuickKey[] =
        kind === "reduce-size"
          ? COMPRESS_KEYS
          : kind === "graph"
            ? GRAPH_KEYS
            : [isChoice(kind) ? CHOICES[kind].key : QUICK_KEY[kind as QuickKind]];
      const values = Object.fromEntries(keys.map((key) => [key, host.quickValue(field.ord, key)]));
      host.send({ cmd: "defaults", note: host.note, ord: field.ord, values });
    } else if (isEdit(button.dataset.saeRun)) {
      host.startEdit(field, button.dataset.saeRun);
    } else if (isChoice(button.dataset.saeRun)) {
      host.runChoice(field, button.dataset.saeRun);
    } else if (button.dataset.saeFile !== undefined) {
      this.close(true);
      host.pickFile(field, Number(button.dataset.saeFile));
    } else if (button.dataset.saeRepeat !== undefined) {
      field.repeat = !field.repeat;
      button.setAttribute("aria-checked", String(field.repeat));
    } else {
      const history = button.dataset.saeHistory;
      if (history === "undo" || history === "redo") {
        this.close(false);
        host.sendHistory(field, history, Number(button.dataset.saeSteps));
      }
    }
    return true;
  }

  refresh(): void {
    const menu = this.menu;
    if (menu?.kind === "speed" || menu?.kind === "volume") this.syncQuick(menu);
    else if (menu && isChoice(menu.kind)) this.syncChoice(menu);
    else if (menu?.kind === "graph") this.syncGraph(menu);
    for (const graph of this.graphs.values()) graph.syncSettings(this.host);
  }

  graph(field: FieldControls): void {
    let graph = this.graphs.get(field);
    if (!graph) {
      graph = new FieldGraph(field, this.host);
      this.graphs.set(field, graph);
      this.resized?.observe(graph.node);
    }
    if (field.track) graph.show(field.track);
    else graph.clear();
  }

  dropGraph(field: FieldControls): void {
    const graph = this.graphs.get(field);
    if (!graph) return;
    this.graphs.delete(field);
    this.resized?.unobserve(graph.node);
    graph.node.remove();
    graph.dispose();
  }

  graphState(field: FieldControls): GraphState | null {
    return this.graphs.get(field)?.state() ?? null;
  }

  setCursor(field: FieldControls, ms: number): void {
    this.graphs.get(field)?.setCursor(ms);
  }

  progress(field: FieldControls, ms: number | null): void {
    this.graphs.get(field)?.progress(ms);
  }

  seekable(url: string): Promise<string | null> {
    return seekableCopy(url);
  }

  countdown(field: FieldControls, seconds: number): void {
    this.graphs.get(field)?.countdown(seconds);
  }

  setViewport(field: FieldControls, startMs: number, endMs: number): void {
    this.graphs.get(field)?.setViewport(startMs, endMs);
  }

  setCursorAtClientX(field: FieldControls, clientX: number): { cursorMs: number; cursorX: number } | null {
    return this.graphs.get(field)?.setCursorAtClientX(clientX) ?? null;
  }

  historyChanged(field: FieldControls): void {
    if (this.menu?.field === field && (this.menu.kind === "undo" || this.menu.kind === "redo")) this.fill(this.menu);
  }

  sourceInfo(field: FieldControls, event: SourceInfoEvent): void {
    const info = this.info.get(field);
    if (!info || info.filename !== field.filename) return;
    info.text = event.text;
    info.error = event.error;
    this.showSourceInfo(field);
  }

  private toggleOf(menu: OpenMenu): HTMLButtonElement | null {
    return menu.field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${menu.kind}"]`);
  }

  // Fixed, not absolute: Anki's field list scrolls (overflow:auto) and would cut a menu off at the last field.
  // Below its split button, or above it when only there is room; kept beside the button while the page scrolls.
  private place(): void {
    const menu = this.menu;
    const split = menu?.node.parentElement;
    if (!menu || !split) return;
    const anchor = split.getBoundingClientRect();
    const scrolled = menu.node.scrollTop;
    menu.node.style.maxHeight = ""; // its own height, from its styles
    const { width, height } = menu.node.getBoundingClientRect();
    const below = innerHeight - anchor.bottom - 2;
    const above = anchor.top - 2;
    const up = height > below && above > below;
    const room = Math.max(MIN_MENU_HEIGHT, up ? above : below);
    if (height > room) menu.node.style.maxHeight = `${room}px`; // it scrolls: a button past the window can't be reached
    menu.node.scrollTop = scrolled;
    const shown = Math.min(height, room);
    menu.node.style.top = `${Math.max(0, Math.min(up ? above - shown : anchor.bottom + 2, innerHeight - shown))}px`;
    menu.node.style.left = `${Math.max(0, Math.min(anchor.left, innerWidth - width))}px`;
  }

  private item(role: string, text: string): HTMLButtonElement {
    const node = document.createElement("button");
    node.type = "button";
    node.className = "sae-menu-item";
    node.setAttribute("role", role);
    node.textContent = text;
    return node;
  }

  private fill(menu: OpenMenu): void {
    const field = menu.field;
    const kind = menu.kind;
    if (kind === "speed" || kind === "volume") {
      this.fillQuick(menu, kind);
      return;
    }
    if (isChoice(kind)) {
      this.fillChoice(menu, kind);
      return;
    }
    if (kind === "graph") {
      this.fillGraph(menu);
      return;
    }
    if (kind === "file") {
      // The picker (SPEC C8): each file with its position; the picked one is checked.
      menu.node.replaceChildren(
        ...field.files.map((name, index) => {
          const node = this.item("menuitemradio", `${index + 1} ${name}`);
          node.dataset.saeFile = String(index);
          node.setAttribute("aria-checked", String(index === field.file));
          return node;
        }),
      );
      return;
    }
    if (kind !== "play") {
      menu.node.replaceChildren(
        ...field.history[kind].map((label, index) => {
          const node = this.item("menuitem", label);
          node.dataset.saeHistory = kind;
          node.dataset.saeSteps = String(index + 1);
          return node;
        }),
      );
      return;
    }
    const repeat = this.item("menuitemcheckbox", TEXT.repeat);
    repeat.dataset.saeRepeat = "";
    repeat.title = TEXT.repeatTitle;
    repeat.setAttribute("aria-checked", String(field.repeat));
    const label = document.createElement("label");
    label.className = "sae-menu-field";
    label.append(TEXT.repeatPause);
    const input = document.createElement("input");
    Object.assign(input, { type: "number", min: "0", max: String(MAX_REPEAT_PAUSE), step: "0.1", value: String(field.pause) });
    input.dataset.saeRepeatPause = "";
    label.append(input, "s");
    menu.node.replaceChildren(repeat, label);
  }

  // The Speed or Volume popover: a number field, a slider, presets, run buttons and Promote (F-SPL-01..04).
  private fillQuick(menu: OpenMenu, kind: QuickKind): void {
    const spec = QUICK[kind];
    const ord = menu.field.ord;
    const id = (name: string): string => `sae-split-${ord}-${kind}-${name}`;
    const range = (type: "number" | "range", name: string): HTMLInputElement => {
      const input = document.createElement("input");
      Object.assign(input, { type, min: String(spec.min), max: String(spec.max), step: String(spec.step) });
      input.dataset.testid = id(name);
      input.dataset.saeQuick = name;
      input.setAttribute("aria-label", spec.inputLabel);
      return input;
    };
    const button = (text: string, data: string, value: string, testid: string): HTMLButtonElement => {
      const node = document.createElement("button");
      node.type = "button";
      node.className = "sae-pop-button";
      node.textContent = text;
      node.dataset[data] = value;
      node.dataset.testid = id(testid);
      return node;
    };
    const head = document.createElement("div");
    head.className = "sae-pop-head";
    const title = document.createElement("strong");
    title.textContent = TITLES[kind];
    const value = range("number", "value");
    const unit = document.createElement("label");
    if (kind === "speed") {
      unit.append("x", value);
    } else {
      unit.append(value, "dB");
    }
    head.append(title, unit, this.saveButton(id("save-default")));
    const description = document.createElement("p");
    description.className = "sae-pop-desc";
    description.textContent = spec.description;
    const ends = document.createElement("div");
    ends.className = "sae-pop-range";
    for (const end of [spec.min, spec.max]) {
      const span = document.createElement("span");
      span.textContent = spec.format(end);
      ends.append(span);
    }
    const presets = document.createElement("div");
    presets.className = "sae-pop-row";
    for (const preset of spec.presets) {
      const node = button(spec.format(preset), "saePreset", String(preset), `preset-${preset}`);
      node.title = spec.format(preset);
      presets.append(node);
    }
    const runs = document.createElement("div");
    runs.className = "sae-pop-row";
    for (const [op, text] of spec.runs) {
      if (menu.field.root.querySelector(`[data-sae-command="${op}"]`)) runs.append(button(text, "saeRun", op, `run-${op}`));
    }
    menu.node.classList.add("sae-popover");
    menu.node.replaceChildren(head, description, range("range", "slider"), ends, presets, runs);
    this.syncQuick(menu);
  }

  // A pick-one popover: the values with the field's own checked, Promote and a run button (F-SPL-01, F-SPL-04).
  private fillChoice(menu: OpenMenu, kind: ChoiceKind): void {
    const spec = CHOICES[kind];
    const id = (name: string): string => `sae-split-${menu.field.ord}-${kind}-${name}`;
    const head = document.createElement("div");
    head.className = "sae-pop-head";
    const title = document.createElement("strong");
    title.textContent = TITLES[kind];
    head.append(title, this.saveButton(id("save-default")));
    const description = document.createElement("p");
    description.className = "sae-pop-desc";
    description.textContent = spec.description;
    const options = spec.options.map(([value, label, tooltip]) => {
      const node = this.item("menuitemradio", label);
      node.dataset.saeChoice = value;
      node.dataset.testid = id(`preset-${value}`);
      node.title = tooltip;
      return node;
    });
    const run = document.createElement("button");
    run.type = "button";
    run.className = "sae-pop-button";
    run.textContent = spec.run;
    run.dataset.saeRun = kind;
    run.dataset.testid = id(`run-${kind}`);
    const runs = document.createElement("div");
    runs.className = "sae-pop-row";
    runs.append(run);
    menu.node.classList.add("sae-popover");
    menu.node.replaceChildren(head, description, ...options, ...(kind === "reduce-size" ? [this.advanced(menu)] : []), runs);
    this.syncChoice(menu);
  }

  // The Graph popover (F-TB-07, F-GRA-11): what the analysis should know of the speaker and the recording,
  // the hole bridging, Draw and Promote, as the original's.
  private fillGraph(menu: OpenMenu): void {
    const head = document.createElement("div");
    head.className = "sae-pop-head";
    const title = document.createElement("strong");
    title.textContent = "Graph";
    head.append(title, this.saveButton("sae-graph-save-default"));
    const description = document.createElement("p");
    description.className = "sae-pop-desc";
    description.textContent = GRAPH_TEXT.description;
    const parts: HTMLElement[] = [head, description];
    for (const choice of GRAPH_CHOICES) {
      const heading = document.createElement("h4");
      heading.textContent = choice.title;
      parts.push(heading);
      if (choice.note) {
        const note = document.createElement("p");
        note.className = "sae-pop-desc";
        note.textContent = choice.note;
        parts.push(note);
      }
      for (const [value, label, tooltip] of choice.options) {
        const node = this.item("menuitemradio", label);
        node.dataset.saeGraphChoice = `${choice.key}=${value}`;
        node.dataset.testid = `sae-graph-${choice.slug}-${value}`;
        node.title = tooltip;
        parts.push(node);
      }
    }
    const heading = document.createElement("h4");
    heading.textContent = GRAPH_TEXT.connect;
    const note = document.createElement("p");
    note.className = "sae-pop-desc";
    note.textContent = GRAPH_TEXT.connectNote;
    const row = document.createElement("label");
    row.className = "sae-pop-range";
    const slider = document.createElement("input");
    Object.assign(slider, { type: "range", min: String(DROPOUTS.min), max: String(DROPOUTS.max), step: String(DROPOUTS.step) });
    slider.dataset.saeGraphSlider = "";
    slider.dataset.testid = "sae-graph-connect-dropouts-slider";
    slider.setAttribute("aria-label", GRAPH_TEXT.connect);
    const shown = document.createElement("span");
    shown.dataset.saeGraphShown = "";
    row.append(slider, shown);
    const draw = document.createElement("button");
    draw.type = "button";
    draw.className = "sae-pop-button";
    draw.textContent = GRAPH_TEXT.draw;
    draw.dataset.saeGraphDraw = "";
    draw.dataset.testid = "sae-graph-draw";
    const runs = document.createElement("div");
    runs.className = "sae-pop-row";
    runs.append(draw);
    menu.node.classList.add("sae-popover", "sae-graph-pop");
    menu.node.replaceChildren(...parts, heading, note, row, runs);
    this.syncGraph(menu);
  }

  private syncGraph(menu: OpenMenu): void {
    const ord = menu.field.ord;
    menu.node.querySelectorAll<HTMLElement>("[data-sae-graph-choice]").forEach((node) => {
      const [key, value] = (node.dataset.saeGraphChoice as string).split("=");
      node.setAttribute("aria-checked", String(this.host.quickValue(ord, key as QuickKey) === value));
    });
    const value = this.host.quickValue(ord, DROPOUTS.key);
    const slider = menu.node.querySelector<HTMLInputElement>("[data-sae-graph-slider]");
    if (slider && slider !== document.activeElement) slider.value = String(value);
    const shown = menu.node.querySelector<HTMLElement>("[data-sae-graph-shown]");
    if (shown) shown.textContent = `${value} ms`;
  }

  // A graph-area control (F-GRA-03): the field's own value, and a shown graph drawn again with it at once.
  private onGraphControl(control: HTMLInputElement | HTMLSelectElement, ended: boolean): boolean {
    const key = control.dataset.saeGraphKey as QuickKey | undefined;
    if (!key) return false;
    const entry = Array.from(this.graphs).find(([, graph]) => graph.node.contains(control));
    if (!entry) return true;
    const [field] = entry;
    let value: string | number = control.value;
    if (key === DROPOUTS.key) {
      if (control.value.trim() === "" || !Number.isFinite(Number(control.value))) {
        if (ended) control.value = String(this.host.quickValue(field.ord, key));
        return true;
      }
      value = clampDropouts(Number(control.value));
      if (ended) control.value = String(value);
    }
    if (this.host.quickValue(field.ord, key) === value) return true;
    this.host.setLocal(field.ord, key, value as never);
    this.host.analyze(field, false);
    return true;
  }

  // Compress's Advanced Params: the source's current values, then the caps (F-TB-12). Closed at first, as
  // the original's; opening it asks Python for the source once per file.
  private advanced(menu: OpenMenu): HTMLDetailsElement {
    const id = (name: string): string => `sae-split-${menu.field.ord}-reduce-size-size-reduction-${name}`;
    const details = document.createElement("details");
    details.className = "sae-advanced";
    details.dataset.testid = id("advanced-params");
    const summary = document.createElement("summary");
    summary.textContent = "Advanced Params";
    const info = document.createElement("p");
    info.className = "sae-pop-desc sae-source-info";
    info.hidden = true;
    const cap = (key: CapKey, name: string, text: string, help: string, control: HTMLInputElement | HTMLSelectElement) => {
      const label = document.createElement("label");
      label.className = "sae-menu-field";
      label.title = help;
      control.dataset.saeCap = key;
      control.dataset.testid = id(name);
      label.append(text, control);
      return label;
    };
    const bitrate = document.createElement("input");
    Object.assign(bitrate, { type: "number", min: String(SIZE_REDUCTION_BITRATE_KBPS_RANGE[0]), max: String(SIZE_REDUCTION_BITRATE_KBPS_RANGE[1]), step: "1" });
    const select = (options: ReadonlyArray<readonly [number, string]>): HTMLSelectElement => {
      const node = document.createElement("select");
      for (const [value, text] of options) node.append(new Option(text, String(value)));
      return node;
    };
    details.append(
      summary,
      info,
      cap("size_reduction_bitrate_kbps", "bitrate-kbps", "Bitrate cap (kbps)", TEXT.bitrateHelp, bitrate),
      cap("size_reduction_sample_rate_hz", "sample-rate-hz", "Sample rate cap (Hz)", TEXT.sampleRateHelp,
        select(SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.map((rate) => [rate, String(rate)] as const))),
      cap("size_reduction_channels", "channels", "Channel cap", TEXT.channelsHelp, select([[1, "Mono"], [2, "Stereo"]])),
    );
    // `toggle` does not bubble, so it gets its own listener.
    details.addEventListener("toggle", () => {
      if (details.open) this.requestSourceInfo(menu.field);
      if (this.menu === menu) this.place(); // it grew or shrank
    });
    return details;
  }

  private requestSourceInfo(field: FieldControls): void {
    if (field.filename === null) return;
    if (this.info.get(field)?.filename !== field.filename) {
      this.info.set(field, { filename: field.filename, text: null, error: false });
      this.host.send({ cmd: "source-info", note: this.host.note, ord: field.ord, file: field.file });
    }
    this.showSourceInfo(field);
  }

  private showSourceInfo(field: FieldControls): void {
    const menu = this.menu;
    const node = menu?.field === field ? menu.node.querySelector<HTMLElement>(".sae-source-info") : null;
    const info = this.info.get(field);
    if (!node || !info || info.filename !== field.filename) return;
    const state = info.text === null ? "-loading" : info.error ? "-error" : "";
    node.hidden = false;
    node.textContent = info.text ?? TEXT.sourceInfoLoading;
    node.dataset.testid = `sae-split-${field.ord}-reduce-size-size-reduction-source-metadata${state}`;
    this.place();
  }

  private saveButton(testid: string): HTMLButtonElement {
    const save = document.createElement("button");
    save.type = "button";
    save.className = "sae-pop-button sae-pop-save";
    save.dataset.saeSave = "";
    save.dataset.testid = testid;
    save.innerHTML = icon("save");
    save.title = TEXT.saveDefaults;
    save.setAttribute("aria-label", TEXT.saveDefaults);
    return save;
  }

  // A Compress cap the user sets makes the whole level and caps the field's own, as the original's
  // sizeReductionEdited did: new defaults then leave all four alone (F-SPL-06).
  private setCompress(ord: number, values: Partial<Pick<QuickSettings, (typeof COMPRESS_KEYS)[number]>>): void {
    for (const key of COMPRESS_KEYS) this.host.setLocal(ord, key, (values[key] ?? this.host.quickValue(ord, key)) as never);
  }

  // The checked value, Compress's caps, and the run button's tooltip: the primary button's (F-TB-11).
  private syncChoice(menu: OpenMenu): void {
    const kind = menu.kind as ChoiceKind;
    const value = this.host.quickValue(menu.field.ord, CHOICES[kind].key);
    menu.node.querySelectorAll<HTMLElement>("[data-sae-choice]").forEach((node) => {
      node.setAttribute("aria-checked", String(node.dataset.saeChoice === value));
    });
    menu.node.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-sae-cap]").forEach((node) => {
      node.value = String(this.host.quickValue(menu.field.ord, node.dataset.saeCap as CapKey));
    });
    const run = menu.node.querySelector<HTMLElement>("[data-sae-run]");
    if (!run) return;
    if (kind === "convert") run.title = convertTitle(value as ConvertFormat);
    else if (kind === "reduce-size") run.title = compressTitle(value as SizeReductionMode);
    else run.title = SHARE_TITLE;
  }

  // Shows the field's value in the popover's controls, except ``typing``, which keeps what the user typed.
  private syncQuick(menu: OpenMenu, typing: HTMLInputElement | null = null): void {
    const value = this.host.quickValue(menu.field.ord, QUICK_KEY[menu.kind as QuickKind]);
    menu.node.querySelectorAll<HTMLInputElement>("[data-sae-quick]").forEach((input) => {
      if (input !== typing) input.value = String(value);
    });
    menu.node.querySelectorAll<HTMLElement>("[data-sae-preset]").forEach((node) => {
      node.setAttribute("aria-pressed", String(Number(node.dataset.saePreset) === value));
    });
  }

  private setQuick(menu: OpenMenu, raw: number, typing: HTMLInputElement | null): void {
    const kind = menu.kind as QuickKind;
    if (!Number.isFinite(raw)) return;
    this.host.setLocal(menu.field.ord, QUICK_KEY[kind], clampQuick(QUICK[kind], raw));
    this.syncQuick(menu, typing);
  }

  private onInput(event: Event): void {
    const input = event.target instanceof HTMLInputElement ? event.target : null;
    if (input && this.onGraphControl(input, false)) return;
    const menu = this.menu;
    if (input?.dataset.saeGraphSlider !== undefined && menu?.node.contains(input)) {
      this.host.setLocal(menu.field.ord, DROPOUTS.key, clampDropouts(Number(input.value)));
      this.syncGraph(menu);
      return;
    }
    if (!input || input.dataset.saeQuick === undefined || !menu?.node.contains(input) || input.value.trim() === "") return;
    this.setQuick(menu, Number(input.value), input);
  }

  private onChange(event: Event): void {
    const menu = this.menu;
    const control = event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement ? event.target : null;
    if (control && this.onGraphControl(control, true)) return;
    if (!menu || !control || !menu.node.contains(control)) return;
    const key = control.dataset.saeCap as CapKey | undefined;
    if (key) {
      const raw = Number(control.value);
      if (Number.isFinite(raw) && control.value.trim() !== "") this.setCompress(menu.field.ord, { [key]: clampCap(key, raw) });
      this.syncChoice(menu);
      return;
    }
    if (control.dataset.saeQuick !== undefined) {
      this.syncQuick(menu); // typing ended: show the clamped value
      return;
    }
    if (control.dataset.saeRepeatPause === undefined) return;
    const field = menu.field;
    const value = Number(control.value);
    this.host.setPause(field, Number.isFinite(value) ? Math.round(Math.min(MAX_REPEAT_PAUSE, Math.max(0, value)) * 10) / 10 : 0);
    control.value = String(field.pause);
  }

  private onKeyDown(event: KeyboardEvent): void {
    const menu = this.menu;
    if (!menu) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      this.close(true);
      return;
    }
    const items = Array.from(menu.node.querySelectorAll<HTMLElement>("[role^=menuitem]"));
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (index < 0 && document.activeElement instanceof HTMLInputElement) return; // arrows step the number
    const next =
      event.key === "ArrowDown" ? index + 1 : event.key === "ArrowUp" ? index - 1 : event.key === "Home" ? 0 : event.key === "End" ? -1 : null;
    if (next === null || !items.length) return;
    event.preventDefault();
    items[(next + items.length) % items.length].focus();
  }
}

const createMenus: MenusFactory = (host) => new SplitMenus(host);
(window as Window & { __snappyLazy?: MenusFactory }).__snappyLazy = createMenus;
