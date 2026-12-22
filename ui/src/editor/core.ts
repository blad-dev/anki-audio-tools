// editor-core.js: loaded once per editor webview from /_addons/<package>/web/ (SPEC §5.3).
//
// Python's bootstrap calls window.__snappy.mount(data) for every note (or queues data in
// window.__snappyQ until this script has loaded). Mounting is synchronous: the toolbar is
// cloned from one pre-parsed <template>, and one delegated listener per document handles
// every control. Python answers edits through window.__snappy.receive(event). The split buttons' menus are
// in editor-lazy.js, fetched at their first use (P12).
import type {
  BridgeCommand,
  BridgeEvent,
  EditOp,
  ConvertFormat,
  ShareTarget,
  FieldEvent,
  GraphEvent,
  GraphSettings,
  HistoryDirection,
  HistoryEvent,
  MountData,
  MountField,
  PlaySettings,
  QuickKey,
  QuickSettings,
  SourceEvent,
  StatusEvent,
  StatusKind,
  ToolbarButton,
  ToolbarCommand,
} from "../shared/contracts";
import { icon, type IconName } from "./icons";
import { errorPage } from "./links";
import { playbackWindow, type Range } from "./region";
import {
  type AudioCopy,
  type ChoiceKind,
  type FieldControls,
  type GraphState,
  type Mark,
  type MenuHost,
  type MenuKind,
  type Menus,
  type MenusFactory,
  type PlayState,
  QUICK_KEY,
  QUICK_OF,
  type RegionButton,
  type RegionOp,
  SHARE_TITLE,
  TITLES,
  compressTitle,
  convertTitle,
  DENOISE_NAMES,
  denoiseTitle,
  HUM_TITLE,
  PAUSES_TITLE,
  PAUSE_KEYS,
  formatLabel,
  isChoice,
  isEdit,
  isMenuKind,
  levelLabel,
} from "./shared";

const loadStarted = performance.now();
let loadMs = 0;
// editor-lazy.js sits beside this file (/_addons/<package>/web/).
const LAZY_URL = ((document.currentScript as HTMLScriptElement | null)?.src || "editor-core.js").replace(
  /editor-core\.js(?=[?#]|$)/,
  "editor-lazy.js",
);

const TEXT = {
  play: "Play",
  pause: "Pause",
  playTitle: "Play or pause the current audio",
  help: "Help",
  helpTitle: "Show editor help",
  processing: "Processing...",
  missing: "The referenced audio file was not found in Anki's media folder.",
  unsupported: "This audio format cannot be played in Snappy Audio Editor.",
  unsupportedAfterEdit: "The edited audio format cannot be played in Snappy Audio Editor.",
  unavailable: "Browser audio is unavailable.",
  noAudio: "No [sound:...] reference found in the current field.",
  convertToMp3: "Convert to MP3",
  analyzing: "Analyzing...",
  graph: "Graph",
  graphTitle: "Draw a pitch/intensity graph",
  redraw: "Redraw",
  redrawTitle: "Redraw the pitch graph",
};

type RowCommand = Exclude<ToolbarCommand, RegionOp>;
type RowButton = ToolbarButton & { command: RowCommand };
const isRegionButton = (item: ToolbarButton): item is RegionButton => item.command === "delete-selection" || item.command === "delete-rest";
const isRowButton = (item: ToolbarButton): item is RowButton => !isRegionButton(item);

// Label, tooltip and icon of each toolbar button, in toolbar order (the original's texts and icons, F-TB-01).
const BUTTONS: Readonly<Record<RowCommand, readonly [string, string, IconName]>> = {
  play: [TEXT.play, TEXT.playTitle, "play"],
  graph: [TEXT.graph, TEXT.graphTitle, "chart-line"],
  "show-file": ["Folder", "Show the current audio file in its folder", "folder-open"],
  share: ["Share", SHARE_TITLE, "share"],
  denoise: ["Denoise", denoiseTitle("standard"), "sparkles"],
  "remove-pauses": ["Shorten Pauses", PAUSES_TITLE, "timer-reset"],
  slower: ["Slower", "Create a new file with slower audio", "snail"],
  faster: ["Faster", "Create a new file with faster audio", "hare"],
  "volume-down": ["Volume -", "Create a new file with quieter audio", "volume-1"],
  "volume-up": ["Volume +", "Create a new file with louder audio", "volume-2"],
  "pitch-hum": ["Pitch Hum", HUM_TITLE, "waves"],
  convert: ["Convert", convertTitle("source"), "file-audio"],
  "reduce-size": ["Compress Audio", compressTitle("normal"), "minimize-2"],
  undo: ["Undo", "Undo the last action and restore the previous file", "undo-2"],
  redo: ["Redo", "Redo the last undone action and restore the next file", "redo-2"],
};
const ALL_TEXT: ToolbarButton[] = [...(Object.keys(BUTTONS) as RowCommand[]), "delete-selection" as const, "delete-rest" as const].map(
  (command) => ({ command, mode: "text" }),
);

const SHARE_NAMES: Readonly<Record<ShareTarget, string>> = { catbox: "Catbox", litterbox: "Litterbox" };
// How long Graph waits for an analysis the engine already has before it shows that it is analyzing.
const SHOW_ANALYZING_MS = 20;
// Graphs drawn by themselves wait this long, so that a note the user only passes by costs nothing (P1).
const DRAW_BY_ITSELF_MS = 50;

const DEFAULT_QUICK: QuickSettings = {
  speed_step: 1.5,
  volume_step_db: 15,
  output_format: "source",
  share_target: "litterbox",
  size_reduction_mode: "normal",
  size_reduction_bitrate_kbps: 64,
  size_reduction_sample_rate_hz: 32000,
  size_reduction_channels: 1,
  denoise_algorithm: "standard",
  dpdfnet_attn_limit_db: 12,
  pause_aggressiveness: "normal",
  pause_detection_algorithm: "silencedetect",
  pause_silencedetect_threshold_db: -45,
  pause_silencedetect_min_silence_seconds: 0.3,
  pause_silencedetect_min_speech_seconds: 0.1,
  pause_silencedetect_preprocess_denoise: true,
  pause_silero_threshold: 0.5,
  pause_silero_min_silence_seconds: 0.45,
  pause_silero_min_speech_seconds: 0.1,
  pause_silero_preprocess_denoise: false,
  pitch_hum_mode: "direct",
  graph_voice_range: "general",
  graph_recording_condition: "auto",
  graph_smoothness: "very_smooth",
  graph_voice_lock: "balanced",
  graph_connect_short_dropouts_ms: 240,
};

interface MountTiming {
  note: string;
  mountMs: number;
  mountedAt: number | null;
}

type Pycmd = (message: string) => void;
type SnappyWindow = Window & {
  __snappy?: Runtime;
  __snappyQ?: MountData[];
  __snappyE?: BridgeEvent[];
  __snappyTest?: TestApi;
  __snappyLazy?: MenusFactory;
  pycmd?: Pycmd;
};

const win = window as SnappyWindow;

// The picker chip's name (SPEC C8): a long one keeps its start and its end, so the extension stays visible.
function shortName(name: string): string {
  return name.length <= 28 ? name : `${name.slice(0, 13)}…${name.slice(-14)}`;
}

function emptyHistory(): Record<HistoryDirection, string[]> {
  return { undo: [], redo: [] };
}

// The clips Qt WebEngine can't be trusted to seek in: they seek in a WAV copy (seekable.ts), up to this length.
const NO_SEEK = /\.(ogg|oga|opus)$/i;
const MAX_COPY_MS = 300_000; // a mono copy of 5 minutes takes 29 MB

function mediaUrl(filename: string): string {
  return encodeURIComponent(filename).replace(/%2F/g, "/");
}

// Every element is cloned and laid out on each note switch (P1), so a button holds just its text, or just its
// icon with the label as its accessible name.
function commandButton({ command, mode }: RowButton): string {
  const [label, title, iconName] = BUTTONS[command];
  const disabled = command === "undo" || command === "redo" ? " disabled" : "";
  // aria-label before disabled, as a kept toolbar's reset writes them (see reset).
  const named = mode === "icon" ? ` aria-label="${label}"` : "";
  const look = mode === "icon" ? "sae-button sae-icon" : "sae-button";
  return `<button type="button" class="${look}" data-sae-command="${command}" title="${title}"${named}${disabled}>${mode === "icon" ? icon(iconName) : label}</button>`;
}

function toggleButton(kind: MenuKind, popup: "menu" | "dialog", ariaLabel: string): string {
  return (
    `<button type="button" class="sae-button sae-split-toggle" data-sae-menu="${kind}" aria-haspopup="${popup}" aria-expanded="false" ` +
    `aria-label="${ariaLabel}">${icon("chevron-down")}</button>`
  );
}

// One template per toolbar configuration; every mount clones it (P1). The file picker (SPEC C8) is in every
// toolbar, first and hidden until a field has two files: showing it costs a third of inserting it (P1). Slower+Faster and Volume -/+ share a
// popover (F-TB-16, F-TB-17); Play, Undo and Redo are split buttons of their own (F-TB-06, F-TB-19).
function createTemplate(toolbar: readonly RowButton[]): HTMLTemplateElement {
  let html = "";
  for (let index = 0; index < toolbar.length; index += 1) {
    const item = toolbar[index];
    const command = item.command;
    if (isEdit(command)) {
      const kind = QUICK_OF[command];
      let group = commandButton(item);
      while (index + 1 < toolbar.length && isEdit(toolbar[index + 1].command) && QUICK_OF[toolbar[index + 1].command as EditOp] === kind) {
        index += 1;
        group += commandButton(toolbar[index]);
      }
      html += `<span class="sae-split" data-sae-split="${kind}">${group}${toggleButton(kind, "dialog", `${TITLES[kind]} quick settings`)}</span>`;
    } else if (command === "show-file") {
      html += commandButton(item);
    } else {
      const history = command === "undo" || command === "redo";
      const label = `${BUTTONS[command][0]} ${history ? "history" : "quick settings"}`;
      html += `<span class="sae-split" data-sae-split="${command}">${commandButton(item)}${toggleButton(command, history ? "menu" : "dialog", label)}</span>`;
    }
  }
  const template = document.createElement("template");
  const picker =
    '<span class="sae-split" data-sae-split="file" hidden>' +
    '<button type="button" class="sae-button" data-sae-menu="file" aria-haspopup="menu" aria-expanded="false"></button></span>';
  const help = `<button type="button" class="sae-help" aria-expanded="false" title="${TEXT.helpTitle}">${icon("circle-help")}${TEXT.help}</button>`;
  template.innerHTML = `<div class="sae-controls" role="toolbar">${picker}${html}${help}<span class="sae-status" role="status" aria-live="polite"></span></div>`;
  return template;
}

const STYLE =
  ".sae-controls{--sae-border:var(--border,rgba(128,128,128,.55));position:relative;display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin:4px 0 10px;padding:6px 8px;" +
  'border:1px solid var(--sae-border);border-radius:10px;font:12px/1.2 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}' +
  // Room for the file chip on the top border, only where there is one (SPEC C8: one file looks as before).
  ".sae-controls[data-files]{margin-top:14px}" +
  '.sae-controls[data-busy="true"]{border-style:dashed}' +
  // Under .sae-controls, so that Anki's own style of every button does not win.
  ".sae-controls .sae-button{font:inherit;box-sizing:border-box;height:27px;margin:0;padding:4px 8px;border-radius:7px;cursor:pointer;" +
  "border:1px solid var(--sae-border);background:transparent;color:inherit}" +
  ".sae-controls .sae-button.sae-icon{min-width:30px;padding:4px 6px}" +
  // Anki greys a disabled button's text itself: with the fading it would be hardly visible.
  ".sae-controls :is(.sae-button,.sae-graph-zoom button):disabled{opacity:.45;cursor:not-allowed;color:inherit!important;background:transparent!important;" +
  "border-bottom-color:var(--sae-border)!important}" +
  // Help has its row: the triangle before it turns when the panel is open (F-STA-03).
  ".sae-controls .sae-help{display:flex;flex:1 0 100%;align-items:center;gap:5px;margin:0;padding:0;border:0;background:transparent;color:inherit;font:inherit;font-weight:700;cursor:pointer}" +
  '.sae-help::before{content:"";border:solid transparent;border-width:4px 0 4px 6px;border-left-color:currentColor;transform-origin:35% 50%;transition:transform .12s}' +
  ".sae-status{flex:1 0 100%;white-space:pre-wrap}" +
  '.sae-status[data-kind="error"]{font-weight:700}' +
  ".sae-status :is(a,button){margin:0 0 0 6px;padding:0;border:0;background:none;color:inherit;font:inherit;text-decoration:underline;text-underline-offset:2px;cursor:pointer}" +
  ".sae-button>svg{display:block}" +
  ".sae-split{display:inline-flex}.sae-split[hidden]{display:none}" +
  // The file chip sits on the top border, out of the flow: showing it moves no button, and a one-file field looks as before.
  '.sae-split[data-sae-split="file"]{position:absolute;top:-13px;right:10px;background:var(--canvas,Canvas)}' +
  '.sae-controls [data-sae-split="file"]>.sae-button{height:auto;padding:1px 6px;font-size:11px;line-height:13px;border-radius:4px}' +
  ".sae-controls .sae-split>.sae-button:not(:last-of-type){border-right-width:0;border-top-right-radius:0;border-bottom-right-radius:0;padding:4px 6px}" +
  ".sae-controls .sae-split>.sae-button:not(:first-of-type){border-top-left-radius:0;border-bottom-left-radius:0}" +
  ".sae-controls .sae-split>.sae-split-toggle{width:16px;padding:0 1px}.sae-split-toggle>svg{width:12px;height:12px}" +
  ".sae-spin::before{content:'';display:inline-block;width:9px;height:9px;margin-right:6px;vertical-align:-1px;" +
  "border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:sae-spin .8s linear infinite}" +
  "@keyframes sae-spin{to{transform:rotate(360deg)}}";

class Runtime implements MenuHost {
  private templates = new Map<string, HTMLTemplateElement>();
  private template = this.templateFor(ALL_TEXT.filter(isRowButton));
  regionButtons: readonly RegionButton[] = [];
  markerIntervalMs: number | null = null;
  note = "";
  private play: PlaySettings = { repeat: true, pause: 0 };
  private quick: QuickSettings = DEFAULT_QUICK;
  // The values each field position set in its popovers; they outlive the note, as in the original.
  private local = new Map<number, Partial<QuickSettings>>();
  private pauses = new Map<number, number>(); // the pause between repeats set in a Play menu, likewise
  private test = false;
  private fields = new Map<number, FieldControls>();
  private waiting: MountField[] = [];
  private observer: MutationObserver | null = null;
  // The previous note's toolbars, kept in the page until the new note claims them by field position.
  private spare = new Map<number, { root: HTMLElement; template: HTMLTemplateElement }>();
  // The split buttons' menus, once editor-lazy.js has arrived; ``lazy`` is its script while it loads, and
  // ``pending`` the menu the user asked for meanwhile.
  private menus: Menus | null = null;
  private lazy: HTMLScriptElement | null = null;
  private pending: { field: FieldControls; kind: MenuKind | "help" } | null = null;
  // The field whose command Python is working on: one operation at a time locks every field (F-OPS-22).
  private busy: FieldControls | null = null;
  // The field whose Graph or Redraw the user waits for; a failed first analysis takes the graph back.
  private analyzing: FieldControls | null = null;
  // F-GRA-09: the fields whose graphs are still to be drawn by themselves, and the one being analyzed for it.
  private undrawn: FieldControls[] = [];
  private drawing: FieldControls | null = null;
  private drawsGraphs = false;
  // History that arrived before its field mounted (Python reads it on a worker while the page loads), by
  // "ord:file".
  private early = new Map<string, HistoryEvent>();
  readonly timings: MountTiming[] = [];

  constructor() {
    document.addEventListener("click", (event) => this.onClick(event), true);
    // A press on a command keeps the caret in the field being typed in, as the original's buttons.
    document.addEventListener("mousedown", (event) => {
      if (event.target instanceof Element && event.target.closest(".sae-controls :is([data-sae-command],[data-sae-recover])")) event.preventDefault();
    });
    document.addEventListener("pointerover", (event) => this.prepareFrom(event.target));
    document.addEventListener("focusin", (event) => this.prepareFrom(event.target));
    const style = document.createElement("style");
    style.textContent = STYLE;
    document.head.appendChild(style);
  }

  mount(data: MountData): void {
    const started = performance.now();
    this.dispose();
    this.note = data.note;
    this.play = data.play ?? { repeat: true, pause: 0 };
    this.quick = { ...DEFAULT_QUICK, ...data.quick };
    const toolbar = data.toolbar ?? ALL_TEXT;
    this.template = this.templateFor(toolbar.filter(isRowButton));
    this.regionButtons = toolbar.filter(isRegionButton);
    this.markerIntervalMs = data.markers ?? null;
    this.drawsGraphs = data.graph === true;
    this.early.clear();
    if (data.test && !this.test) {
      this.test = true;
      win.__snappyTest = createTestApi(this);
    }
    const timing: MountTiming = { note: data.note, mountMs: 0, mountedAt: null };
    this.timings.push(timing);
    if (this.timings.length > 1000) this.timings.shift();
    this.waiting = data.fields.slice();
    for (const [ord, spare] of this.spare) {
      if (!this.waiting.some((field) => field.ord === ord)) {
        spare.root.remove();
        this.spare.delete(ord);
      }
    }
    this.mountReady(timing);
    if (this.waiting.length) {
      this.observer = new MutationObserver(() => this.mountReady(timing));
      this.observer.observe(document.body, { childList: true, subtree: true });
    }
    timing.mountMs = performance.now() - started;
  }

  receive(event: BridgeEvent): void {
    if (event.note !== this.note) return;
    if (event.type === "defaults") {
      this.applyDefaults(event.quick, event.play);
      return;
    }
    const field = this.fields.get(event.ord);
    if (!field) {
      if (event.type === "history" && this.waiting.some((item) => item.ord === event.ord)) this.early.set(`${event.ord}:${event.file}`, event);
      return;
    }
    if (event.type === "field") {
      this.applyField(field, event);
    } else if (event.type === "history") {
      this.applyHistory(field, event);
    } else if (event.type === "source") {
      this.applySource(field, event);
    } else if (event.type === "source-info") {
      if (event.file === field.file) this.menus?.sourceInfo(field, event);
    } else if (event.type === "graph") {
      this.applyGraph(field, event);
    } else {
      this.applyStatus(field, event);
    }
  }

  private templateFor(toolbar: readonly RowButton[]): HTMLTemplateElement {
    const key = toolbar.map((item) => `${item.command}:${item.mode}`).join(",");
    let template = this.templates.get(key);
    if (!template) {
      template = createTemplate(toolbar);
      this.templates.set(key, template);
    }
    return template;
  }

  quickValue<K extends QuickKey>(ord: number, key: K): QuickSettings[K] {
    return this.local.get(ord)?.[key] ?? this.quick[key];
  }

  setLocal<K extends QuickKey>(ord: number, key: K, value: QuickSettings[K]): void {
    const values = this.local.get(ord) ?? {};
    values[key] = value;
    this.local.set(ord, values);
  }

  setPause(field: FieldControls, seconds: number): void {
    field.pause = seconds;
    this.pauses.set(field.ord, seconds);
  }

  // Convert and Compress name the field's format and level (F-TB-11, F-TB-12); written only when changed (P1).
  syncTitles(field: FieldControls): void {
    const titles: ReadonlyArray<readonly [string, string]> = [
      ["convert", convertTitle(this.quickValue(field.ord, "output_format"))],
      ["reduce-size", compressTitle(this.quickValue(field.ord, "size_reduction_mode"))],
      ["denoise", denoiseTitle(this.quickValue(field.ord, "denoise_algorithm"))],
    ];
    for (const [command, title] of titles) {
      const button = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${command}"]`);
      if (button && button.title !== title) button.title = title;
    }
  }

  // New defaults reach every field position that has not set its own value (F-SPL-06); a value equal to the
  // new default is no longer the field's own.
  private applyDefaults(quick: QuickSettings, play: PlaySettings): void {
    quick = { ...DEFAULT_QUICK, ...quick };
    this.quick = quick;
    for (const values of this.local.values()) {
      for (const key of Object.keys(values) as QuickKey[]) {
        if (values[key] === quick[key]) delete values[key];
      }
    }
    // Repeat is a field's own from its mount on, the pause its position's; the next note starts from both.
    this.play = play;
    for (const [ord, pause] of this.pauses) if (pause === play.pause) this.pauses.delete(ord);
    for (const field of this.fields.values()) {
      field.pause = this.pauses.get(field.ord) ?? play.pause;
      this.syncTitles(field);
    }
    this.menus?.refresh();
  }

  private mountReady(timing: MountTiming): void {
    const started = performance.now();
    const still: MountField[] = [];
    for (const field of this.waiting) {
      const container = document.querySelector(`.field-container[data-index="${field.ord}"]`);
      if (!container) {
        still.push(field);
        continue;
      }
      // A field Anki kept keeps its toolbar: cloning and laying out a new one on every switch froze the page
      // past P1. Resetting gives exactly what a new clone shows.
      const spare = this.spare.get(field.ord);
      this.spare.delete(field.ord);
      const kept = spare?.template === this.template && spare.root.previousElementSibling === container;
      let root: HTMLElement;
      if (spare && kept) {
        root = spare.root;
      } else {
        spare?.root.remove();
        root = (this.template.content.firstElementChild as HTMLElement).cloneNode(true) as HTMLElement;
        root.dataset.saeOrd = String(field.ord);
        container.after(root);
      }
      const files = field.files.slice();
      root.dataset.saeSource = files[0];
      const histories = files.map(emptyHistory);
      const controls: FieldControls = {
        ord: field.ord,
        files,
        file: 0,
        filename: files[0],
        root,
        status: root.querySelector(".sae-status") as HTMLElement,
        audio: null,
        histories,
        history: histories[0],
        state: "stopped",
        repeat: this.play.repeat,
        pause: this.pauses.get(field.ord) ?? this.play.pause,
        wait: null,
        ready: null,
        afterEdit: false,
        exhausted: false,
        moved: false,
        copy: null,
        graph: false,
        track: null,
        analyses: 0,
        marks: new Map(),
        windowEnd: Infinity,
        frame: 0,
      };
      this.fields.set(field.ord, controls);
      if (this.drawsGraphs) this.undrawn.push(controls);
      if (kept) this.reset(controls);
      this.syncPicker(controls);
      this.syncTitles(controls);
      if (this.busy) this.setLocked(controls, true);
      for (let index = 0; index < files.length; index += 1) {
        const early = this.early.get(`${field.ord}:${index}`);
        if (early) this.applyHistory(controls, early);
      }
    }
    this.waiting = still;
    if (!still.length) {
      for (const spare of this.spare.values()) spare.root.remove();
      this.spare.clear();
      this.observer?.disconnect();
      this.observer = null;
    }
    if (this.fields.size && timing.mountedAt === null) timing.mountedAt = performance.now();
    if (this.undrawn.length) {
      const { note } = this;
      window.setTimeout(() => {
        if (this.note === note) this.drawNext();
      }, DRAW_BY_ITSELF_MS);
    }
    if (timing.mountMs) timing.mountMs += performance.now() - started;
  }

  private dispose(): void {
    this.closeMenus();
    this.busy = null;
    this.analyzing = this.drawing = null;
    this.undrawn = [];
    this.observer?.disconnect();
    this.observer = null;
    for (const field of this.fields.values()) {
      this.stopPlayback(field);
      this.menus?.dropGraph(field);
      this.dropCopy(field);
      if (field.audio) {
        field.audio.removeAttribute("src"); // frees the media player now, not at the next collection
        field.audio.load?.();
        field.audio.remove();
      }
      this.spare.set(field.ord, { root: field.root, template: this.template });
    }
    this.fields.clear();
    const spares = new Set(Array.from(this.spare.values(), (spare) => spare.root));
    document.querySelectorAll<HTMLElement>(".sae-controls").forEach((node) => {
      if (!spares.has(node)) node.remove();
    });
  }

  // A kept toolbar back to its template state; playback and menus were already stopped and closed by dispose.
  private reset(field: FieldControls): void {
    const active = document.activeElement;
    if (active instanceof HTMLElement && field.root.contains(active)) active.blur();
    this.setLocked(field, false);
    field.root.querySelector(".sae-graph")?.remove();
    const help = field.root.querySelector(".sae-help-body");
    if (help) {
      help.previousElementSibling?.setAttribute("aria-expanded", "false");
      help.remove();
    }
    this.setGraphButton(field);
    delete field.status.dataset.kind;
    if (field.status.classList.contains("sae-spin")) field.status.classList.remove("sae-spin");
    if (field.status.textContent) field.status.textContent = "";
    if (field.status.hasAttribute("title")) field.status.removeAttribute("title");
  }

  fieldFor(target: EventTarget | null): FieldControls | null {
    const root = target instanceof Element ? target.closest<HTMLElement>(".sae-controls") : null;
    if (!root) return null;
    const field = this.fields.get(Number(root.dataset.saeOrd));
    return field && field.root === root ? field : null;
  }

  // The pointer or focus reaching a toolbar prepares its audio (P6) and fetches the tooltips and menus.
  private prepareFrom(target: EventTarget | null): void {
    const field = this.fieldFor(target);
    if (!field) return;
    this.prepare(field);
    this.loadMenus();
  }

  // The menus now, or null while editor-lazy.js loads (it is fetched once per page and kept).
  private loadMenus(): Menus | null {
    if (this.menus) return this.menus;
    const factory = win.__snappyLazy;
    if (factory) {
      this.menus = factory(this);
      return this.menus;
    }
    if (!this.lazy) {
      const script = (this.lazy = document.createElement("script"));
      const failed = () => {
        script.remove();
        this.lazy = null;
        this.pending = null;
      };
      script.src = LAZY_URL;
      script.onerror = failed;
      script.onload = () => {
        const menus = this.loadMenus();
        const wanted = this.pending;
        this.pending = null;
        if (menus) {
          for (const field of this.fields.values()) {
            if (!field.track) continue;
            menus.graph(field);
            this.makeCopy(field);
          }
        }
        if (!menus) failed();
        else if (wanted && this.fields.get(wanted.field.ord) === wanted.field) {
          if (wanted.kind === "help") this.toggleHelp(wanted.field);
          else if (!this.busy) menus.open(wanted.field, wanted.kind);
        }
      };
      document.head.appendChild(script);
    }
    return null;
  }

  // Help opens at any time, also while an edit runs.
  private toggleHelp(field: FieldControls): void {
    const toggle = field.root.querySelector<HTMLElement>(".sae-help");
    const menus = this.loadMenus();
    if (menus && toggle) menus.help(field, toggle);
    else this.pending = { field, kind: "help" };
  }

  private closeMenus(): void {
    this.pending = null;
    this.menus?.close(false);
  }

  private prepare(field: FieldControls): HTMLAudioElement | null {
    if (field.filename === null) return field.audio;
    const media = mediaUrl(field.filename);
    const url = this.copyOf(field) ?? media;
    if (!field.audio) {
      const audio = (field.audio = document.createElement("audio"));
      audio.preload = "auto";
      audio.hidden = true;
      audio.addEventListener("ended", () => this.onEnded(field, audio));
      audio.addEventListener("timeupdate", () => this.atWindowEnd(field, audio)); // frames stop in a hidden window
      audio.addEventListener("error", () => {
        if (field.state === "playing") void this.explainError(field, audio);
      });
      field.root.appendChild(audio);
    }
    // Paused or playing audio keeps the source it has: a new one would start over.
    const src = field.audio.getAttribute("src");
    if (src !== url && (field.state === "stopped" || src !== media)) this.setSource(field, field.audio, url);
    return field.audio;
  }

  private setSource(field: FieldControls, audio: HTMLAudioElement, url: string): void {
    audio.setAttribute("src", url);
    audio.load?.();
    field.exhausted = false;
  }

  // The WAV copy of the field's Ogg clip once there is one.
  private copyOf(field: FieldControls): string | null {
    return field.copy !== null && field.copy.filename === field.filename ? field.copy.url : null;
  }

  // An Ogg clip gets its copy as soon as its graph is drawn, for a cursor or selection to play from; a stopped clip
  // moves to it at once, so the next Play click only plays (P6).
  private makeCopy(field: FieldControls): void {
    const filename = field.filename;
    if (filename === null || !NO_SEEK.test(filename) || field.copy?.filename === filename) return;
    this.dropCopy(field);
    const menus = this.loadMenus();
    if (!menus || !field.track || field.track.duration_ms > MAX_COPY_MS) return;
    const copy: AudioCopy = { filename, url: null, made: null };
    field.copy = copy;
    copy.made = menus.seekable(mediaUrl(filename)).then((url) => {
      copy.made = null;
      if (field.copy !== copy) {
        if (url !== null) URL.revokeObjectURL(url); // the field moved on
        return;
      }
      copy.url = url;
      if (field.state === "stopped" && field.audio) this.prepare(field);
    });
  }

  private dropCopy(field: FieldControls): void {
    if (field.copy?.url) URL.revokeObjectURL(field.copy.url);
    field.copy = null;
  }

  private onClick(event: Event): void {
    const target = event.target instanceof Element ? event.target : null;
    if (this.menus?.click(event, target)) return;
    const button = target?.closest<HTMLButtonElement>("[data-sae-command],[data-sae-menu],[data-sae-recover],.sae-help") ?? null;
    if (!button) return;
    const field = this.fieldFor(button);
    if (field && button.classList.contains("sae-help")) {
      this.toggleHelp(field);
      return;
    }
    if (!field || button.disabled || this.busy) return;
    event.preventDefault();
    const menuKind = button.dataset.saeMenu;
    if (menuKind !== undefined) {
      if (!isMenuKind(menuKind)) return;
      if (this.menus?.isOpen()) {
        this.menus.close(false);
        return;
      }
      const menus = this.loadMenus();
      if (menus) menus.open(field, menuKind);
      else this.pending = { field, kind: menuKind };
      return;
    }
    if (button.dataset.saeRecover !== undefined) {
      this.startConvert(field, "mp3", button.dataset.saeRecover);
      return;
    }
    const command = button.dataset.saeCommand;
    if (command === "undo" || command === "redo") {
      this.sendHistory(field, command, 1);
    } else if (command === "play") {
      this.playPause(field);
    } else if (isEdit(command)) {
      this.startEdit(field, command);
    } else if (isChoice(command)) {
      this.runChoice(field, command);
    } else if (command === "show-file") {
      this.send({ cmd: "reveal", note: this.note, ord: field.ord, file: field.file });
    } else if (command === "graph") {
      this.analyze(field, true);
    } else if (command === "delete-selection" || command === "delete-rest") {
      this.deleteRegion(field, command);
    }
  }

  playPause(field: FieldControls): void {
    if (field.state === "playing") {
      this.pausePlayback(field);
    } else if (field.state === "paused" && field.repeat && this.partial(field)) {
      this.startPlayback(field, true, false, true); // a paused repeat of a selection starts its loop over (F-PLY-04)
    } else {
      this.startPlayback(field, field.state === "stopped" || field.moved, false);
    }
  }

  // Graph and Redraw (F-TB-07) stop playback and lock the toolbar until the graph is drawn. A shown graph
  // follows its field's file and settings by itself (``wait`` false): playback and the toolbar carry on.
  analyze(field: FieldControls, wait: boolean): void {
    if (this.busy || this.fields.get(field.ord) !== field || (!wait && !field.graph)) return;
    if (field.filename === null) {
      if (wait) this.setStatus(field, "error", TEXT.noAudio, { code: "AQE-MEDIA-001" });
      return;
    }
    if (wait) {
      this.hold(field);
      this.analyzing = field;
      field.marks.delete(field.filename); // Graph and Redraw start the file's cursor over (F-GRA-08)
    }
    field.graph = true;
    this.send({ cmd: "analyze", note: this.note, ord: field.ord, file: field.file, settings: this.graphSettings(field.ord) });
    const menus = this.loadMenus(); // the drawing code arrives while the engine works
    if (!wait) return;
    field.track = null;
    menus?.prepareGraph(field); // while the engine answers, the page has nothing else to do (P5)
    // Then the toolbar locks, "Analyzing..." and Redraw show and the graph area is cleared, as the original cleared its
    // track, and laid out. A clip analyzed ahead of the click is drawn before that: locking and unlocking the
    // toolbar around it would only cost it layouts and a frame (P5).
    window.setTimeout(() => {
      if (this.analyzing !== field || field.track) return;
      this.showLock();
      this.setGraphButton(field);
      this.setStatus(field, "processing", TEXT.analyzing, { spin: true });
      this.loadMenus()?.graph(field);
    }, SHOW_ANALYZING_MS);
  }

  // F-GRA-09: one field's graph after another. The user did not ask for them, so they lock and stop nothing; an
  // operation of the user's goes first, and its end goes on here.
  private drawNext(): void {
    if (this.drawing || this.busy) return;
    const field = this.undrawn.find((each) => !each.graph && each.filename !== null);
    this.undrawn = field ? this.undrawn.slice(this.undrawn.indexOf(field) + 1) : [];
    if (!field) return;
    this.drawing = field;
    field.graph = true;
    this.analyze(field, false);
    this.menus?.prepareGraph(field);
    window.setTimeout(() => {
      if (this.drawing !== field || field.track) return;
      this.setGraphButton(field);
      if (!field.status.textContent) this.setStatus(field, "processing", TEXT.analyzing, { spin: true });
      this.loadMenus()?.graph(field);
    }, SHOW_ANALYZING_MS);
  }

  private graphSettings(ord: number): GraphSettings {
    return {
      voice_range: this.quickValue(ord, "graph_voice_range"),
      recording_condition: this.quickValue(ord, "graph_recording_condition"),
      smoothness: this.quickValue(ord, "graph_smoothness"),
      voice_lock: this.quickValue(ord, "graph_voice_lock"),
      connect_short_dropouts_ms: this.quickValue(ord, "graph_connect_short_dropouts_ms"),
    };
  }

  private setGraphButton(field: FieldControls): void {
    const button = field.root.querySelector<HTMLButtonElement>('[data-sae-command="graph"]');
    if (!button) return;
    const state = field.graph ? "redraw" : "graph";
    if (button.dataset.saeGraph === state) return;
    button.dataset.saeGraph = state;
    const [label, title] = field.graph ? [TEXT.redraw, TEXT.redrawTitle] : [TEXT.graph, TEXT.graphTitle];
    button.title = title;
    if (button.hasAttribute("aria-label")) button.setAttribute("aria-label", label);
    else button.textContent = label;
  }

  // An analysis of the file the field shows now is drawn; one of a file it moved away from is dropped.
  // The toolbar unlocks first: the drawing's own layout is then the only one (P5).
  private applyGraph(field: FieldControls, event: GraphEvent): void {
    const asked = this.analyzing === field; // by a click on Graph; an edit's lock is not this event's to end
    if (asked) this.analyzing = null;
    if (field.graph && event.file === field.file && event.filename === field.filename) {
      field.track = event;
      field.analyses += 1;
    }
    if (asked) {
      this.setStatus(field, "info", "");
      this.unlock(field);
    } else if (this.drawing === field && field.status.textContent === TEXT.analyzing) {
      this.setStatus(field, "info", "");
    }
    this.setGraphButton(field);
    if (field.track === event) {
      this.loadMenus()?.graph(field);
      this.makeCopy(field); // after the drawing, which the user waits for (P5)
      if (field.state === "playing") this.tick(field);
      if (this.drawing === field) this.drawing = null;
      this.drawNext();
    }
  }

  // --- F-GRA-05, F-PLY-04: the cursor and where playback starts ----------------------------------------------

  mark(field: FieldControls): Mark {
    const key = field.filename ?? "";
    let mark = field.marks.get(key);
    if (!mark) field.marks.set(key, (mark = { cursorMs: 0 }));
    return mark;
  }

  // The selection when it is a part of the clip: what repeat loops, and where playback finishes.
  partial(field: FieldControls): Range | null {
    const track = field.track;
    const selection = track && track.filename === field.filename ? (this.mark(field).selection ?? null) : null;
    return selection && track && (selection.startMs > 0 || selection.endMs < track.duration_ms) ? selection : null;
  }

  // What Play plays: from the cursor to the end of the selection or clip; after an edit from the region's start. A
  // field without a drawn graph for its file plays the whole file.
  private windowOf(field: FieldControls, fromRegionStart: boolean): Range | null {
    const track = field.track;
    if (!track || track.filename !== field.filename) return null;
    const mark = field.marks.get(field.filename ?? "");
    const selection = mark?.selection ?? null;
    return playbackWindow(fromRegionStart ? 0 : (mark?.cursorMs ?? 0), selection, track.duration_ms);
  }

  suspend(field: FieldControls): boolean {
    if (field.state !== "playing") return false;
    field.audio?.pause();
    return true;
  }

  moved(field: FieldControls, patch: { cursorMs?: number; selection?: Range | null }, resume: boolean): void {
    const mark = this.mark(field);
    if (patch.cursorMs !== undefined) mark.cursorMs = patch.cursorMs;
    if (patch.selection !== undefined) mark.selection = patch.selection;
    const audio = field.audio;
    if (!audio) return;
    const region = this.windowOf(field, false);
    field.windowEnd = region && region.endMs < (field.track?.duration_ms ?? 0) ? region.endMs : Infinity;
    const start = region?.startMs ?? mark.cursorMs;
    if (resume && field.state === "playing") {
      this.clearWait(field);
      this.playFrom(field, audio, start, false);
      this.tick(field);
    } else if (field.state === "paused") {
      field.moved = true; // the next Play starts there
    }
  }

  resume(field: FieldControls): void {
    if (field.state !== "playing" || !field.audio) return;
    this.playAudio(field, field.audio);
    this.tick(field);
  }

  // The cursor line follows the audio, one frame at a time, while a graph is shown (F-GRA-01).
  private tick(field: FieldControls): void {
    if (field.frame || !field.track) return;
    const step = () => {
      field.frame = 0;
      const audio = field.audio;
      if (field.state !== "playing" || !audio) return;
      if (!audio.paused) {
        this.menus?.progress(field, audio.currentTime * 1000);
        if (this.atWindowEnd(field, audio)) return;
      }
      field.frame = requestAnimationFrame(step);
    };
    field.frame = requestAnimationFrame(step);
  }

  // The selection's end: the clip would play on, but not for us.
  private atWindowEnd(field: FieldControls, audio: HTMLAudioElement): boolean {
    if (field.state !== "playing" || audio.paused || audio.currentTime * 1000 < field.windowEnd) return false;
    this.passEnded(field, audio);
    return true;
  }

  send(command: BridgeCommand): void {
    win.pycmd?.("snappy:" + JSON.stringify(command));
  }

  // An edit carries the field's own Speed or Volume value (F-SPL-01); Python clamps it again (F-SPL-03).
  startEdit(field: FieldControls, op: EditOp): void {
    this.lock(field);
    this.setStatus(field, "processing", TEXT.processing);
    const value = this.quickValue(field.ord, QUICK_KEY[QUICK_OF[op]]);
    this.send({ cmd: "edit", note: this.note, ord: field.ord, file: field.file, op, value });
  }

  runChoice(field: FieldControls, kind: ChoiceKind): void {
    if (kind === "convert") {
      this.startConvert(field, this.quickValue(field.ord, "output_format"));
      return;
    }
    if (kind === "reduce-size") {
      const mode = this.quickValue(field.ord, "size_reduction_mode");
      this.lock(field);
      this.setStatus(field, "processing", `Compressing audio with ${levelLabel(mode)} compression...`);
      this.send({
        cmd: "compress",
        note: this.note,
        ord: field.ord,
        file: field.file,
        mode,
        bitrate_kbps: this.quickValue(field.ord, "size_reduction_bitrate_kbps"),
        sample_rate_hz: this.quickValue(field.ord, "size_reduction_sample_rate_hz"),
        channels: this.quickValue(field.ord, "size_reduction_channels"),
      });
      return;
    }
    if (kind === "denoise") {
      const algorithm = this.quickValue(field.ord, "denoise_algorithm");
      this.lock(field);
      this.setStatus(field, "processing", `Denoising with ${DENOISE_NAMES[algorithm]}...`);
      const limit_db = this.quickValue(field.ord, "dpdfnet_attn_limit_db");
      this.send({ cmd: "denoise", note: this.note, ord: field.ord, file: field.file, algorithm, limit_db });
      return;
    }
    if (kind === "pitch-hum") {
      this.lock(field);
      this.setStatus(field, "processing", "Rendering pitch hum...");
      this.send({ cmd: "pitch-hum", note: this.note, ord: field.ord, file: field.file, mode: this.quickValue(field.ord, "pitch_hum_mode") });
      return;
    }
    if (kind === "remove-pauses") {
      const detector = this.quickValue(field.ord, "pause_detection_algorithm");
      const keys = PAUSE_KEYS[detector];
      this.lock(field);
      this.setStatus(field, "processing", TEXT.processing);
      this.send({
        cmd: "remove-pauses",
        note: this.note,
        ord: field.ord,
        file: field.file,
        aggressiveness: this.quickValue(field.ord, "pause_aggressiveness"),
        detector,
        threshold: this.quickValue(field.ord, keys[0]),
        min_silence_seconds: this.quickValue(field.ord, keys[1]),
        min_speech_seconds: this.quickValue(field.ord, keys[2]),
        preprocess_denoise: this.quickValue(field.ord, keys[3]),
      });
      return;
    }
    const target = this.quickValue(field.ord, "share_target");
    this.lock(field);
    this.setStatus(field, "processing", `Sharing to ${SHARE_NAMES[target]}...`);
    this.send({ cmd: "share", note: this.note, ord: field.ord, file: field.file, target });
  }

  // Python cuts nothing if the field's file is no longer the one the selection was made on (F-OPS-21).
  deleteRegion(field: FieldControls, op: RegionOp): void {
    const part = this.partial(field);
    if (this.busy || !part || field.filename === null) return;
    const keep = op === "delete-rest";
    this.lock(field);
    this.setStatus(field, "processing", keep ? "Deleting rest..." : "Deleting region...");
    this.send({
      cmd: "region",
      note: this.note,
      ord: field.ord,
      file: field.file,
      source: field.filename,
      start_ms: Math.round(part.startMs),
      end_ms: Math.round(part.endMs),
      keep,
    });
  }

  // ``source``: the file the page could not play, so Python converts nothing if the field moved on (F-PLY-05).
  private startConvert(field: FieldControls, format: ConvertFormat, source?: string): void {
    this.lock(field);
    this.setStatus(field, "processing", `Converting to ${formatLabel(format)}...`);
    const command = { cmd: "convert", note: this.note, ord: field.ord, file: field.file, format } as const;
    this.send(source === undefined ? command : { ...command, source });
  }

  sendHistory(field: FieldControls, direction: HistoryDirection, steps: number): void {
    this.lock(field);
    this.send({ cmd: "history", note: this.note, ord: field.ord, file: field.file, direction, steps });
  }

  // The chip's menu picked a file (SPEC C8): playback stops, and the toolbar, Play and history act on that file.
  pickFile(field: FieldControls, index: number): void {
    if (this.busy || this.fields.get(field.ord) !== field || index < 0 || index >= field.files.length) return;
    if (index === field.file) return;
    this.stopPlayback(field);
    this.select(field, index);
    this.setStatus(field, "info", "");
    this.follow(field);
  }

  private select(field: FieldControls, index: number): void {
    field.file = index;
    field.filename = field.files[index] ?? null;
    field.history = field.histories[index] ?? emptyHistory();
    if (field.filename === null) {
      delete field.root.dataset.saeSource;
    } else {
      field.root.dataset.saeSource = field.filename;
    }
    this.syncPicker(field);
    this.updateHistoryButtons(field);
    this.menus?.historyChanged(field);
  }

  // A shown graph follows the field to its new file (F-GRA-08), as the original's resetGraphAfterEdit.
  private follow(field: FieldControls): void {
    if (field.graph && field.filename !== null && field.track?.filename !== field.filename) this.analyze(field, false);
  }

  // A field with several files shows the picker chip first in its toolbar: the picked file's position and name.
  // It is a button like the others, so the busy lock disables it too. It sits out of the toolbar's flow, so showing
  // or hiding it with the new note moves no button.
  private syncPicker(field: FieldControls): void {
    const chip = field.root.querySelector<HTMLButtonElement>('[data-sae-menu="file"]') as HTMLButtonElement;
    const split = chip.parentElement as HTMLElement;
    const shown = field.files.length > 1;
    if (shown) {
      const name = field.files[field.file];
      const text = `${field.file + 1}/${field.files.length} ${shortName(name)} ▾`;
      if (chip.textContent !== text) chip.textContent = text;
      if (chip.title !== name) chip.title = name;
    }
    if (split.hidden === shown) {
      split.hidden = !shown;
      if (shown) field.root.dataset.files = "";
      else delete field.root.dataset.files;
    }
  }

  // Dispatching stops playback, closes the menu and disables every field's controls (F-OPS-22).
  private lock(field: FieldControls): void {
    this.hold(field);
    this.showLock();
  }

  // The lock itself: no command runs until ``field``'s result. showLock() disables the controls.
  private hold(field: FieldControls): void {
    this.busy = field;
    this.closeMenus();
    for (const each of this.fields.values()) this.stopPlayback(each);
  }

  private showLock(): void {
    for (const each of this.fields.values()) this.setLocked(each, true);
  }

  // Only the busy field's result or final status ends the lock.
  private unlock(field: FieldControls): void {
    if (this.busy !== field) return;
    this.busy = null;
    for (const each of this.fields.values()) this.setLocked(each, false);
    this.drawNext();
  }

  private setLocked(field: FieldControls, locked: boolean): void {
    if (locked) {
      field.root.dataset.busy = "true";
    } else {
      delete field.root.dataset.busy;
    }
    // Only real changes are written (P1): even a write of the same value dirties the toolbar's style. Undo and
    // redo are set by updateHistoryButtons, so unlocking does not enable them just to disable them again.
    field.root.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLSelectElement>("button:not(.sae-help),input,select").forEach((node) => {
      const command = (node as HTMLElement).dataset.saeCommand;
      if (!locked && (command === "undo" || command === "redo")) return;
      if (node.disabled !== locked) node.disabled = locked;
    });
    if (!locked) this.updateHistoryButtons(field);
  }

  private updateHistoryButtons(field: FieldControls): void {
    for (const direction of ["undo", "redo"] as const) {
      const node = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${direction}"]`);
      if (!node) continue;
      const disabled = !!this.busy || field.history[direction].length === 0;
      if (node.disabled !== disabled) node.disabled = disabled;
    }
  }

  private applyHistory(field: FieldControls, event: HistoryEvent): void {
    if (event.file >= field.files.length) return;
    field.histories[event.file] = { undo: event.undo, redo: event.redo };
    if (event.file !== field.file) return;
    field.history = field.histories[event.file];
    this.updateHistoryButtons(field);
    this.menus?.historyChanged(field);
  }

  // The toolbar's Play and the graph area's (F-GRA-03).
  private setPlayState(field: FieldControls, state: PlayState): void {
    if (field.state === state) return;
    field.state = state;
    if (state !== "playing" && field.frame) {
      cancelAnimationFrame(field.frame);
      field.frame = 0;
    }
    if (state === "stopped") this.menus?.progress(field, null); // the line goes back to the placed cursor
    const label = state === "playing" ? TEXT.pause : TEXT.play;
    field.root.querySelectorAll<HTMLButtonElement>('[data-sae-command="play"]').forEach((button) => {
      if (button.hasAttribute("aria-label")) {
        button.setAttribute("aria-label", label);
        button.innerHTML = icon(state === "playing" ? "pause" : "play");
      } else {
        button.textContent = label;
      }
    });
  }

  private startPlayback(field: FieldControls, fromStart: boolean, afterEdit: boolean, atRegionStart = afterEdit): void {
    const audio = this.prepare(field);
    this.clearWait(field);
    if (field.filename === null || !audio) {
      this.setStatus(field, "error", TEXT.noAudio, { code: "AQE-MEDIA-001" });
      return;
    }
    for (const other of this.fields.values()) if (other !== field) this.stopPlayback(other); // one at a time
    field.afterEdit = afterEdit;
    field.moved = false;
    if (audio.error) {
      void this.explainError(field, audio);
      return;
    }
    const region = this.windowOf(field, atRegionStart);
    field.windowEnd = region && region.endMs < (field.track?.duration_ms ?? 0) ? region.endMs : Infinity;
    this.setPlayState(field, "playing");
    if (fromStart) this.playFrom(field, audio, region?.startMs ?? 0, afterEdit);
    else this.playAudio(field, audio);
    this.tick(field);
  }

  // Plays from ``ms``. A clip that played to its end is loaded anew first; one still loading waits for its metadata
  // before it seeks. An Ogg clip seeks in its copy, and waits for one being made; without a copy it is loaded anew,
  // which mostly works.
  private playFrom(field: FieldControls, audio: HTMLAudioElement, ms: number, afterEdit: boolean): void {
    if (ms > 0 && field.copy?.made && field.copy.filename === field.filename) {
      let wanted = true;
      field.ready = () => (wanted = false);
      void field.copy.made.then(() => {
        if (!wanted || field.audio !== audio || field.state !== "playing") return;
        field.ready = null;
        this.playFrom(field, audio, ms, afterEdit);
      });
      return;
    }
    const copy = this.copyOf(field);
    if (ms > 0 && copy !== null && audio.getAttribute("src") !== copy) this.setSource(field, audio, copy);
    const seeks = audio.readyState >= HTMLMediaElement.HAVE_METADATA && Math.abs(audio.currentTime * 1000 - ms) > 1;
    if (field.exhausted || (seeks && copy !== audio.getAttribute("src") && NO_SEEK.test(field.filename ?? ""))) {
      field.exhausted = false;
      audio.load?.();
    }
    if (audio.readyState < HTMLMediaElement.HAVE_METADATA && (afterEdit || ms > 0)) {
      this.playWhenLoaded(field, audio, ms);
      return;
    }
    if (audio.readyState >= HTMLMediaElement.HAVE_METADATA && Math.abs(audio.currentTime * 1000 - ms) > 1) {
      audio.currentTime = ms / 1000;
    }
    this.playAudio(field, audio);
  }

  // An edited file plays once the browser knows its duration and format, as in the original (F-PLY-03); a user's
  // Play click plays at once instead, inside its gesture.
  private playWhenLoaded(field: FieldControls, audio: HTMLAudioElement, ms: number): void {
    const loaded = () => {
      field.ready = null;
      if (field.audio !== audio || field.state !== "playing") return;
      if (ms > 0) audio.currentTime = ms / 1000;
      this.playAudio(field, audio);
    };
    audio.addEventListener("loadedmetadata", loaded, { once: true });
    field.ready = () => audio.removeEventListener("loadedmetadata", loaded);
  }

  // A refused play (no autoplay without a gesture) leaves the field stopped; an AbortError is our own pause.
  private playAudio(field: FieldControls, audio: HTMLAudioElement): void {
    void audio.play()?.catch((error: unknown) => {
      if ((error as Error | null)?.name === "NotAllowedError" && field.audio === audio) this.stopPlayback(field);
    });
  }

  private pausePlayback(field: FieldControls): void {
    this.clearWait(field);
    field.audio?.pause();
    this.setPlayState(field, "paused");
  }

  private stopPlayback(field: FieldControls): void {
    this.clearWait(field);
    field.audio?.pause();
    this.setPlayState(field, "stopped");
  }

  private clearWait(field: FieldControls): void {
    if (field.wait !== null) {
      clearTimeout(field.wait);
      this.menus?.countdown(field, 0);
    }
    field.wait = null;
    field.ready?.();
    field.ready = null;
  }

  private onEnded(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.audio !== audio) return;
    field.exhausted = true;
    this.passEnded(field, audio);
  }

  // A pass reached its end, the clip's or the selection's. Without repeat playback stops, with the cursor back at the
  // selection's start; with it the pass starts again there, or at the clip's start, after the field's pause (F-PLY-02).
  private passEnded(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.state !== "playing") return;
    audio.pause();
    const part = this.partial(field);
    if (part) this.mark(field).cursorMs = part.startMs;
    if (!field.repeat) {
      this.setPlayState(field, "stopped");
      return;
    }
    if (field.pause > 0) this.menus?.countdown(field, field.pause);
    field.wait = setTimeout(() => {
      this.clearWait(field);
      if (field.state !== "playing") return;
      const again = this.partial(field);
      field.windowEnd = again ? again.endMs : Infinity;
      this.playFrom(field, audio, again?.startMs ?? 0, false);
      this.tick(field);
    }, field.pause * 1000);
  }

  // A missing file answers 404 from Anki's media server; anything else is the format or the browser.
  private async explainError(field: FieldControls, audio: HTMLAudioElement): Promise<void> {
    this.stopPlayback(field);
    const src = audio.getAttribute("src") ?? "";
    const media = mediaUrl(field.filename ?? "");
    const mediaError = audio.error?.code ?? 0;
    let missing = false;
    try {
      missing = (await fetch(media, { method: "HEAD" })).status === 404;
    } catch {
      // unknown: treat it as the browser's
    }
    if (this.fields.get(field.ord) !== field || audio.getAttribute("src") !== src) return;
    const unsupported = mediaError === 3 || mediaError === 4;
    if (missing) {
      this.setStatus(field, "error", TEXT.missing, { code: "AQE-MEDIA-002" });
    } else if (unsupported) {
      this.setStatus(field, "error", field.afterEdit ? TEXT.unsupportedAfterEdit : TEXT.unsupported, { code: "AQE-PLAYBACK-002" });
      if (field.filename !== null) this.offerMp3(field, field.filename);
    } else {
      this.setStatus(field, "error", TEXT.unavailable);
    }
  }

  private offerMp3(field: FieldControls, filename: string): void {
    const action = document.createElement("button");
    action.type = "button";
    action.textContent = TEXT.convertToMp3;
    action.dataset.saeRecover = filename;
    action.dataset.testid = `sae-convert-to-mp3-${field.ord}`;
    action.disabled = this.busy !== null;
    field.status.append(action);
  }

  // The status line (F-STA-01): a coded error links to its help page; ``spin`` is the spinner the original showed while
  // it analyzed (F-TB-07).
  private setStatus(field: FieldControls, kind: StatusKind, text: string, more: { code?: string; title?: string; spin?: boolean } = {}): void {
    const { code, title = "", spin = false } = more;
    field.status.classList.toggle("sae-spin", spin);
    field.status.dataset.kind = kind;
    field.status.textContent = code ? `${code}: ${text}` : text;
    field.status.title = title;
    const page = code ? errorPage(code) : null;
    if (page === null) return;
    const help = document.createElement("a");
    help.href = page;
    help.rel = "noopener noreferrer";
    help.textContent = TEXT.help;
    field.status.append(help);
  }

  private applyStatus(field: FieldControls, event: StatusEvent): void {
    this.setStatus(field, event.kind, event.text, { code: event.code, title: event.title });
    if (event.kind === "processing") return;
    if (this.analyzing === field || (this.drawing === field && this.busy !== field && event.kind === "error")) {
      // Graph or Redraw failed: the cleared graph area goes, and the button reads Graph again.
      if (this.analyzing === field) this.analyzing = null;
      if (this.drawing === field) this.drawing = null;
      field.graph = false;
      this.menus?.dropGraph(field);
      this.setGraphButton(field);
    }
    this.unlock(field);
    this.drawNext();
  }

  // The user changed the field's audio by hand: follow it, but play only when asked (F-HIS-01). The picked file
  // stays picked where it moved, else the first is; Python sends every file's history next (SPEC C8).
  private applySource(field: FieldControls, event: SourceEvent): void {
    this.stopPlayback(field);
    const picked = field.filename;
    const kept = picked !== null && event.files[field.file] === picked;
    field.files = event.files.slice();
    field.histories = field.files.map(emptyHistory);
    this.select(field, kept ? field.file : Math.max(0, picked === null ? 0 : field.files.indexOf(picked)));
    if (this.busy !== field) this.setStatus(field, "info", "");
    this.follow(field);
  }

  private applyField(field: FieldControls, event: FieldEvent): void {
    if (event.file < field.files.length) {
      field.files[event.file] = event.filename;
      this.select(field, event.file);
    }
    this.setStatus(field, "info", event.text ?? "");
    this.unlock(field);
    this.startPlayback(field, true, true); // play after an edit, undo or redo (F-PLY-03, F-HIS-01)
    this.follow(field);
  }
}

interface TestApi {
  loadMs: number;
  timings: MountTiming[];
  playing(ord: number): boolean;
  audio(ord: number): HTMLAudioElement | null;
  playback(ord: number): { state: PlayState; repeat: boolean; pause: number; label: string; src: string | null } | null;
  // The <audio> element's load state, as the original's htmlAudioReadinessState.
  readiness(ord: number): { state: "none" | "loading_metadata" | "ready" | "failed"; reason: "audio_error" | null };
  // The graph as the original's e2e read it from its SVG (F-GRA-01): the runtime's part and what was drawn.
  graph(ord: number): (GraphCore & GraphState) | null;
  setCursor(ord: number, ms: number): number | null;
  setViewport(ord: number, startMs: number, endMs: number): void;
  setCursorAtClientX(ord: number, clientX: number): { cursorMs: number; cursorX: number } | null;
}

interface GraphCore {
  active: boolean;
  analyses: number;
  graphButtonLabel: string;
  graphButtonState: string;
  allButtonsDisabled: boolean;
  status: string;
  statusKind: string;
  settings: GraphSettings;
}

const NO_GRAPH: GraphState = {
  hidden: true,
  hasTrack: false,
  durationMs: 0,
  sourceFilename: null,
  decoder: null,
  pitchPaths: 0,
  pitchPoints: 0,
  pitchLine: [],
  intensityPoints: 0,
  cursorVisible: false,
  cursorMs: 0,
  anchorMs: 0,
  cursorX: 0,
  progressMs: 0,
  flag: "",
  xAxisLabels: [],
  yAxisLabels: [],
  selection: null,
  markersMs: [],
  draft: null,
  startHandleVisible: false,
  endHandleVisible: false,
  viewportStartMs: 0,
  viewportEndMs: 0,
  colors: { cursor: "", pitch: "", intensity: "" },
  plot: { left: 0, width: 0, redrawnAt: 0 },
  frames: { paintedAt: 0, drawMs: 0, cursorMs: 0, selectionMs: 0, zoomMs: 0, paints: 0 },
};

function createTestApi(runtime: Runtime): TestApi {
  const inside = runtime as unknown as { fields: Map<number, FieldControls>; menus: Menus | null; graphSettings(ord: number): GraphSettings };
  const fields = inside.fields;
  return {
    get loadMs() {
      return loadMs;
    },
    timings: runtime.timings,
    playing: (ord) => {
      const audio = fields.get(ord)?.audio;
      return !!audio && !audio.paused;
    },
    audio: (ord) => fields.get(ord)?.audio ?? null,
    playback: (ord) => {
      const field = fields.get(ord);
      if (!field) return null;
      const label = field.root.querySelector('[data-sae-command="play"]')?.textContent ?? "";
      // The file it plays, also when it plays the file's copy.
      const own = field.audio?.getAttribute("src") ?? null;
      const src = own?.startsWith("blob:") && field.filename !== null ? mediaUrl(field.filename) : own;
      return { state: field.state, repeat: field.repeat, pause: field.pause, label, src };
    },
    readiness: (ord) => {
      const audio = fields.get(ord)?.audio;
      if (!audio) return { state: "none", reason: null };
      if (audio.error) return { state: "failed", reason: "audio_error" };
      return { state: audio.readyState >= HTMLMediaElement.HAVE_METADATA ? "ready" : "loading_metadata", reason: null };
    },
    graph: (ord) => {
      const field = fields.get(ord);
      if (!field) return null;
      const button = field.root.querySelector<HTMLButtonElement>('[data-sae-command="graph"]');
      const buttons = Array.from(field.root.querySelectorAll<HTMLButtonElement>(".sae-button"));
      return {
        ...(inside.menus?.graphState(field) ?? NO_GRAPH),
        active: field.graph,
        analyses: field.analyses,
        graphButtonLabel: button?.getAttribute("aria-label") ?? button?.textContent ?? "",
        graphButtonState: button?.dataset.saeGraph ?? "graph",
        allButtonsDisabled: buttons.every((node) => node.disabled),
        status: field.status.firstChild?.textContent ?? "",
        statusKind: field.status.dataset.kind ?? "",
        settings: inside.graphSettings(ord),
      };
    },
    setCursor: (ord, ms) => {
      const field = fields.get(ord);
      if (!field) return null;
      inside.menus?.setCursor(field, ms);
      return ms;
    },
    setViewport: (ord, startMs, endMs) => {
      const field = fields.get(ord);
      if (field) inside.menus?.setViewport(field, startMs, endMs);
    },
    setCursorAtClientX: (ord, clientX) => {
      const field = fields.get(ord);
      return field ? (inside.menus?.setCursorAtClientX(field, clientX) ?? null) : null;
    },
  };
}

const runtime = new Runtime();
win.__snappy = runtime;
const queued = win.__snappyQ ?? [];
win.__snappyQ = [];
const last = queued[queued.length - 1];
if (last) runtime.mount(last);
const events = win.__snappyE ?? [];
win.__snappyE = [];
for (const event of events) runtime.receive(event);
loadMs = performance.now() - loadStarted;
