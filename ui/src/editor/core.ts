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
  FieldEvent,
  GraphEvent,
  GraphSettings,
  HistoryDirection,
  HistoryEvent,
  MountData,
  MountField,
  PlaySettings,
  PresetOption,
  QuickKey,
  QuickSettings,
  SourceEvent,
  StatusEvent,
  StatusKind,
  ToolbarButton,
  KeyCommand,
  ToolbarCommand,
} from "../shared/contracts";
import { icon } from "./icons";
import { errorPage } from "./links";
import { playbackWindow, type Range } from "./region";
import {
  type AudioCopy,
  type FieldControls,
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
  presetTitle,
  addStyle,
  isChoice,
  isEdit,
  mediaUrl,
  needsEngine,
} from "./shared";
import { setSize } from "./size";
import { BACK, createTemplate, isHistory, isOwn, isStep, isTake, RECORD, type RowButton, STYLE } from "./toolbar";
import { BUTTONS, type RowCommand } from "./buttons";
import { t } from "../shared/t";

const loadStarted = performance.now();
// editor-lazy.js sits beside this file (/_addons/<package>/web/).
const LAZY_URL = ((document.currentScript as HTMLScriptElement | null)?.src || "editor-core.js").replace(
  /editor-core\.js(?=[?#]|$)/,
  "editor-lazy.js",
);

const TEXT = {
  play: BUTTONS.play[0],
  pause: t`Pause`,
  help: t`Help`,
  processing: t`Processing...`,
  noAudio: t`No [sound:...] reference found in the current field.`,
  analyzing: t`Analyzing...`,
  graph: BUTTONS.graph[0],
  redraw: t`Redraw`,
};

const REGION: readonly RegionOp[] = ["copy-selection", "delete-selection", "delete-rest"];
const isRegion = (command?: string): command is RegionOp => REGION.includes(command as RegionOp);
const isRegionButton = (item: ToolbarButton): item is RegionButton => isRegion(item.command);
const isRowButton = (item: ToolbarButton): item is RowButton => !isRegionButton(item);

const ALL_TEXT: ToolbarButton[] = [...(Object.keys(BUTTONS) as RowCommand[]), ...REGION].map(
  (command) => ({ command, mode: "text" }),
);

// How long Graph waits for an analysis the engine already has before it shows that it is analyzing.
const SHOW_ANALYZING_MS = 20;
// Graphs drawn by themselves wait this long, so that a note the user only passes by costs nothing (P1).
const DRAW_BY_ITSELF_MS = 50;
const TYPING_EVERY_MS = 500;
const JUST_STARTED_MS = 300;

export interface MountTiming {
  note: string;
  mountMs: number;
  mountedAt: number | null;
}

type Pycmd = (message: string) => void;
type SnappyWindow = Window & {
  __snappy?: Runtime;
  __snappyQ?: MountData[];
  __snappyE?: BridgeEvent[];
  __snappyTest?: unknown; // e2e only: editor-test.js
  __snappyTestApi?: (runtime: unknown) => unknown;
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


class Runtime implements MenuHost {
  private templates = new Map<string, HTMLTemplateElement>();
  private template = this.templateFor(ALL_TEXT.filter(isRowButton));
  regionButtons: readonly RegionButton[] = [];
  markerIntervalMs = 500;
  markerShift = false;
  markerStrip = false;
  note = "";
  private play: PlaySettings = { repeat: true, pause: 0 };
  private quick = {} as QuickSettings; // Python sends all of them with the first note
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
  // ``pending`` what the user asked of them meanwhile.
  private menus: Menus | null = null;
  private lazy: HTMLScriptElement | null = null;
  private pending: { field: FieldControls; run: (menus: Menus) => void } | null = null;
  // The field whose command Python is working on: one operation at a time locks every field (F-OPS-22).
  busy: FieldControls | null = null;
  private focused: HTMLElement | null = null; // what the lock took the focus from
  engine = "";
  presets: readonly PresetOption[] = [];
  // The field whose Graph or Redraw the user waits for; a failed first analysis takes the graph back.
  private analyzing: FieldControls | null = null;
  // F-GRA-09: the fields whose graphs are still to be drawn by themselves, and the one being analyzed for it.
  private undrawn: FieldControls[] = [];
  private drawing: FieldControls | null = null;
  private drawsGraphs = false;
  // History that arrived before its field mounted (Python reads it on a worker while the page loads), by
  // "ord:file".
  private early = new Map<string, HistoryEvent>();
  private typedAt = -Infinity; // when Python last heard that the user types
  readonly timings: MountTiming[] = [];
  loadMs = 0;

  constructor() {
    document.addEventListener("click", (event) => this.onClick(event), true);
    // A press on a command keeps the caret in the field being typed in, as the original's buttons.
    document.addEventListener("mousedown", (event) => {
      if (event.target instanceof Element && event.target.closest(".sae-controls :is([data-sae-command],[data-sae-recover])")) event.preventDefault();
    });
    document.addEventListener("input", (event) => this.onTyping(event.target), true);
    document.addEventListener("pointerover", (event) => this.prepareFrom(event.target));
    document.addEventListener("focusin", (event) => this.prepareFrom(event.target));
    addStyle(STYLE);
  }

  // Python lets Anki save what is being typed before an edit writes the fields anew.
  private onTyping(target: EventTarget | null): void {
    const now = performance.now();
    if (!this.fields.size || now - this.typedAt < TYPING_EVERY_MS) return;
    if (!(target instanceof Element) || !target.closest(".field-container")) return;
    this.typedAt = now;
    this.send({ cmd: "typing", note: this.note });
  }

  mount(data: MountData): void {
    const started = performance.now();
    this.dispose();
    this.typedAt = -Infinity;
    this.note = data.note;
    this.play = data.play ?? { repeat: true, pause: 0 };
    setSize(data.size ?? 1);
    this.quick = { ...this.quick, ...data.quick };
    this.presets = data.presets ?? [];
    const toolbar = data.toolbar ?? ALL_TEXT;
    this.template = this.templateFor(toolbar.filter(isRowButton));
    this.regionButtons = toolbar.filter(isRegionButton);
    this.markerIntervalMs = data.markers ?? 500;
    this.markerShift = data.shift === true;
    this.markerStrip = this.markerShift || toolbar.filter((item) => isStep(item.command)).length === 2;
    this.drawsGraphs = data.graph === true;
    this.early.clear();
    if (data.test && !this.test) {
      this.test = true;
      win.__snappyTest = win.__snappyTestApi?.(this);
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
    if (event.type === "engine") {
      this.applyEngine(event.text);
      return;
    }
    if (event.note !== this.note) return;
    if (event.type === "defaults") {
      this.applyDefaults(event.quick, event.play);
      return;
    }
    let field = this.fields.get(event.ord);
    if (!field && event.type === "source" && event.html) {
      this.waiting.push(event); // Copy to field: this one had no audio before (SPEC C18)
      this.mountReady(this.timings[this.timings.length - 1]);
      field = this.fields.get(event.ord);
    }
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
    } else if (event.type === "draw") {
      this.drawPreset(field, event.settings);
    } else if (event.type === "recording" || event.type === "take") {
      this.menus?.recording(field, event);
    } else {
      this.applyStatus(field, event);
    }
  }

  // The engine's download goes on or has ended (SPEC §7). Playback and history work without it.
  private applyEngine(text: string): void {
    const before = this.engine;
    this.engine = text;
    if (!text) this.dropSpare(); // their buttons are still disabled
    for (const field of this.fields.values()) this.showEngine(field, before);
    if (!text && before) this.drawNext();
  }

  private showEngine(field: FieldControls, before = ""): void {
    if (field !== this.busy) this.setLocked(field, this.busy !== null);
    const { textContent } = field.status;
    if (!textContent || textContent === before) this.setStatus(field, "info", this.engine);
  }

  private dropSpare(): void {
    for (const spare of this.spare.values()) spare.root.remove();
    this.spare.clear();
  }

  private templateFor(toolbar: readonly RowButton[]): HTMLTemplateElement {
    const key = toolbar.map((item) => `${item.command}:${item.mode}`).join(",");
    let template = this.templates.get(key);
    if (!template) {
      template = createTemplate(toolbar);
      this.menus?.titles(template.content);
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

  // New defaults reach every field position that has not set its own value (F-SPL-06); a value equal to the
  // new default is no longer the field's own.
  private applyDefaults(quick: QuickSettings, play: PlaySettings): void {
    quick = { ...this.quick, ...quick };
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
      this.menus?.syncTitles(field);
    }
    this.menus?.refresh();
  }

  private mountReady(timing: MountTiming): void {
    const started = performance.now();
    const still: MountField[] = [];
    for (const field of this.waiting) {
      const container = document.querySelector(`.field-container[data-index="${field.ord}"],#sae-${this.note}-${field.ord}`);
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
        preset: 0,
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
        due: false,
        held: false,
        asked: 0,
        once: null,
        copy: null,
        graph: false,
        track: null,
        analyses: 0,
        marks: new Map(),
        windowEnd: Infinity,
        frame: 0,
        passes: null,
        passStart: 0,
        said: "",
      };
      this.fields.set(field.ord, controls);
      if (this.drawsGraphs) this.undrawn.push(controls);
      if (kept) this.reset(controls);
      this.syncPicker(controls);
      this.menus?.syncTitles(controls);
      if (this.busy) this.setLocked(controls, true);
      if (this.engine) this.showEngine(controls);
      for (let index = 0; index < files.length; index += 1) {
        const early = this.early.get(`${field.ord}:${index}`);
        if (early) this.applyHistory(controls, early);
      }
    }
    this.waiting = still;
    if (!still.length) {
      this.dropSpare();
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

  private release(field: FieldControls): void {
    this.stopPlayback(field);
    this.menus?.dropGraph(field);
    this.dropCopy(field);
    if (!field.audio) return;
    field.audio.removeAttribute("src"); // frees the media player now, not at the next collection
    field.audio.load?.();
    field.audio.remove();
  }

  private dispose(): void {
    this.closeMenus();
    this.busy = null;
    this.analyzing = this.drawing = null;
    this.undrawn = [];
    this.observer?.disconnect();
    this.observer = null;
    for (const field of this.fields.values()) {
      this.release(field);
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
      const menus = (this.menus = factory(this));
      for (const { content } of this.templates.values()) menus.titles(content);
      for (const field of this.fields.values()) {
        menus.titles(field.root);
        menus.syncTitles(field);
      }
      return menus;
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
        else if (wanted && this.shows(wanted.field)) wanted.run(menus);
      };
      document.head.appendChild(script);
    }
    return null;
  }

  // At once, or when editor-lazy.js has arrived; the last wish counts.
  private withMenus(field: FieldControls, run: (menus: Menus) => void): void {
    const menus = this.loadMenus();
    if (menus) run(menus);
    else this.pending = { field, run };
  }

  shows(field: FieldControls): boolean {
    return this.fields.get(field.ord) === field;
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
      audio.addEventListener("pause", () => this.onPaused(field, audio));
      audio.addEventListener("timeupdate", () => this.atWindowEnd(field, audio)); // frames stop in a hidden window
      audio.addEventListener("error", () => {
        // Also before Play: the pointer has reached the toolbar, or a graph was drawn.
        if (field.state === "playing" || (!this.busy && this.fields.get(field.ord) === field)) this.explainError(field, audio);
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
      this.withMenus(field, (menus) => menus.help(field, button)); // at any time, also while an edit runs
      return;
    }
    const command = button.dataset.saeCommand;
    if (!field || button.disabled || (this.busy && command !== RECORD)) return; // Record is Stop meanwhile
    event.preventDefault();
    const menuKind = button.dataset.saeMenu;
    if (menuKind !== undefined) {
      if (this.menus?.isOpen()) {
        this.menus.close(false);
        return;
      }
      this.withMenus(field, (menus) => this.busy || menus.open(field, menuKind as MenuKind));
      return;
    }
    const unplayable = button.dataset.saeRecover;
    if (unplayable !== undefined) {
      this.withMenus(field, (menus) => menus.commands.convert(field, "mp3", unplayable));
      return;
    }
    if (isHistory(command)) {
      this.sendHistory(field, command, 1);
    } else if (command === "play") {
      this.playPause(field);
    } else if (isEdit(command)) {
      this.startEdit(field, command);
    } else if (isChoice(command) || command === "loudness") {
      this.withMenus(field, (menus) => menus.commands.run(field, command));
    } else if (command === "preset") {
      this.runPreset(field);
    } else if (command === "show-file") {
      this.send({ cmd: "reveal", note: this.note, ord: field.ord, file: field.file });
    } else if (isStep(command)) {
      this.menus?.step(field, command === BACK ? "previous" : "next");
    } else if (isTake(command)) {
      this.menus?.record(field, command);
    } else if (command === "graph") {
      this.analyze(field, true);
    } else if (command === "settings") {
      this.send({ cmd: "settings", note: this.note, ord: field.ord });
    } else if (isRegion(command)) {
      this.withMenus(field, (menus) => menus.commands.cut(field, command));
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
  analyze(field: FieldControls, wait: boolean, settings = this.graphSettings(field.ord)): void {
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
    this.send({ cmd: "analyze", note: this.note, ord: field.ord, file: field.file, settings });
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
      this.setStatus(field, "processing", TEXT.analyzing);
      this.loadMenus()?.graph(field);
    }, SHOW_ANALYZING_MS);
  }

  // F-GRA-09: one field's graph after another. The user did not ask for them, so they lock and stop nothing; an
  // operation of the user's goes first, and its end goes on here.
  private drawNext(): void {
    if (this.drawing || this.busy || this.engine) return;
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
      if (!field.status.textContent) this.setStatus(field, "processing", TEXT.analyzing);
      this.loadMenus()?.graph(field);
    }, SHOW_ANALYZING_MS);
  }

  graphSettings(ord: number): GraphSettings {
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
    const label = field.graph ? TEXT.redraw : TEXT.graph;
    this.menus?.syncTitles(field);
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
      this.setStatus(field, "info", field.said);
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
    return playbackWindow(fromRegionStart || mark?.fromStart ? 0 : (mark?.cursorMs ?? 0), selection, track.duration_ms);
  }

  // Auto-advance holds from one start of playback to the next: a repeated selection of a drawn graph (F-CHO-04).
  private countPasses(field: FieldControls): void {
    const { ord } = field;
    const selected = field.track?.filename === field.filename && this.mark(field).selection;
    field.passes = field.repeat && selected && this.quickValue(ord, "chorusing_auto_advance_by_default") ? { done: 0, of: this.quickValue(ord, "chorusing_auto_advance_repeats") } : null;
  }

  suspend(field: FieldControls): boolean {
    this.menus?.stopTake(field);
    if (field.state !== "playing") return false;
    field.due = field.wait !== null || field.ready !== null; // the next pass, or the first one's file, was on its way
    this.clearWait(field);
    field.held = true;
    field.audio?.pause();
    return true;
  }

  moved(field: FieldControls, patch: { cursorMs?: number; selection?: Range | null; stepped?: boolean }, resume: boolean): void {
    const mark = this.mark(field);
    if (patch.stepped || patch.cursorMs !== undefined) mark.fromStart = patch.stepped;
    if (patch.cursorMs !== undefined) mark.cursorMs = patch.cursorMs;
    if (patch.selection !== undefined) {
      mark.selection = patch.selection;
      mark.stepped = patch.stepped;
      if (!patch.selection) {
        field.passStart = 0; // a cleared selection leaves the whole clip to repeat
        field.passes = null; // and no marker to advance to
      }
    }
    const audio = field.audio;
    if (!audio) return;
    const region = this.windowOf(field, false);
    field.windowEnd = region && region.endMs < (field.track?.duration_ms ?? 0) ? region.endMs : Infinity;
    const start = region?.startMs ?? mark.cursorMs;
    if (resume && field.state === "playing") {
      this.clearWait(field);
      this.countPasses(field);
      field.passStart = start;
      this.playFrom(field, audio, start, false);
      this.tick(field);
    } else if (field.state === "paused") {
      field.moved = true; // the next Play starts there
    }
  }

  resume(field: FieldControls): void {
    if (field.state !== "playing" || !field.audio) return;
    field.held = false;
    if (field.due) this.playPass(field, field.audio);
    else this.playAudio(field, field.audio);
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

  // A shortcut (SPEC C20): the menus know which field it is for.
  key(command: ToolbarCommand | KeyCommand): void {
    const [field] = this.fields.values();
    if (field) this.withMenus(field, (menus) => menus.key(command));
  }

  send(command: BridgeCommand): void {
    // The field can have other files by the time Python reads the command: it says which one was meant.
    const name = "file" in command ? this.fields.get(command.ord)?.files[command.file] : undefined;
    win.pycmd?.("snappy:" + JSON.stringify({ ...command, name }));
  }

  // An edit carries the field's own Speed or Volume value (F-SPL-01); Python clamps it again (F-SPL-03).
  startEdit(field: FieldControls, op: EditOp): void {
    this.lock(field);
    this.setStatus(field, "processing", TEXT.processing);
    const value = this.quickValue(field.ord, QUICK_KEY[QUICK_OF[op]]);
    this.send({ cmd: "edit", note: this.note, ord: field.ord, file: field.file, op, value });
  }

  runPreset(field: FieldControls): void {
    const preset = this.presets[field.preset];
    if (this.busy || !preset) return;
    this.lock(field);
    this.setStatus(field, "processing", presetTitle(preset.name));
    this.send({ cmd: "preset", note: this.note, ord: field.ord, file: field.file, id: preset.id });
  }

  // A preset ends with a graph (F-PRE-02): after its new file that is the page's own work, which locks nothing; when it
  // made no file the user has waited for the graph alone.
  private drawPreset(field: FieldControls, settings: GraphSettings): void {
    if (this.busy === field) {
      this.setStatus(field, "info", "");
      this.unlock(field);
      this.analyze(field, true, settings);
      return;
    }
    field.graph = true;
    this.analyze(field, false, settings);
    this.setGraphButton(field);
    this.loadMenus()?.graph(field);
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
    this.menus?.dropTake(field);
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
    this.menus?.syncButtons(field);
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
  lock(field: FieldControls): void {
    this.hold(field);
    this.showLock();
  }

  // The lock itself: no command runs until ``field``'s result. showLock() disables the controls.
  hold(field: FieldControls): void {
    this.busy = field;
    // The lock takes the focus from who works with the keys (a click with the mouse gives none): kept for unlock().
    const active = document.activeElement;
    this.focused = active?.closest(".sae-popover,.sae-menu")
      ? document.querySelector<HTMLElement>(".sae-controls [data-sae-menu][aria-expanded=true]")
      : (active?.closest<HTMLElement>(".sae-controls button") ?? null);
    this.closeMenus();
    this.quiet();
  }

  playOnce(field: FieldControls, then: () => void): void {
    this.startPlayback(field, true, false, true);
    if (field.state === "playing") field.once = then;
  }

  quiet(): void {
    for (const each of this.fields.values()) this.stopPlayback(each);
  }

  showLock(): void {
    for (const each of this.fields.values()) this.setLocked(each, true);
  }

  // Only the busy field's result or final status ends the lock.
  unlock(field: FieldControls): void {
    if (this.busy !== field) return;
    this.busy = null;
    for (const each of this.fields.values()) this.setLocked(each, false);
    if (this.focused) this.focusAgain(field, this.focused);
    this.drawNext();
  }

  // Undo is off after the last step: Play then has the focus, so the keys go on from this toolbar.
  private focusAgain(field: FieldControls, node: HTMLElement): void {
    this.focused = null;
    if (document.activeElement !== document.body && document.activeElement !== node) return; // it moved on meanwhile
    const usable = node.isConnected && node.matches(":enabled");
    (usable ? node : this.playButton(field))?.focus({ preventScroll: true });
  }

  private playButton(field: FieldControls): HTMLElement | null {
    return field.root.querySelector('[data-sae-command="play"]');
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
      const off = locked || (this.engine !== "" && needsEngine(node));
      if (!off && isOwn(node.dataset.saeCommand)) return;
      if (node.disabled !== off) node.disabled = off;
    });
    if (locked) return;
    this.updateHistoryButtons(field);
    this.menus?.syncButtons(field);
  }

  private updateHistoryButtons(field: FieldControls): void {
    for (const direction of ["undo", "redo"] as const) {
      const node = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${direction}"]`);
      if (!node) continue;
      const disabled = !!this.busy || field.history[direction].length === 0;
      if (node.disabled === disabled) continue;
      const loses = !this.busy && node === document.activeElement;
      node.disabled = disabled;
      if (loses) this.focusAgain(field, node);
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
      this.explainError(field, audio);
      return;
    }
    const region = this.windowOf(field, atRegionStart);
    field.windowEnd = region && region.endMs < (field.track?.duration_ms ?? 0) ? region.endMs : Infinity;
    this.setPlayState(field, "playing");
    if (fromStart) {
      this.countPasses(field);
      field.passStart = region?.startMs ?? 0;
      this.playFrom(field, audio, field.passStart, afterEdit);
    } else this.playAudio(field, audio);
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
    audio.playbackRate = this.quickValue(field.ord, "playback_speed_percent") / 100;
    field.asked = performance.now();
    void audio.play()?.catch((error: unknown) => {
      if ((error as Error | null)?.name === "NotAllowedError" && field.audio === audio) this.stopPlayback(field);
    });
  }

  private pausePlayback(field: FieldControls): void {
    if (field.wait !== null) field.moved = true; // the pass is over: the next Play starts one
    this.clearWait(field);
    field.audio?.pause();
    this.setPlayState(field, "paused");
  }

  // Repeat was switched off: a pass that waits for its pause does not come any more.
  endWait(field: FieldControls): void {
    if (field.wait !== null) this.stopPlayback(field);
  }

  private stopPlayback(field: FieldControls): void {
    this.clearWait(field);
    field.audio?.pause();
    this.setPlayState(field, "stopped");
  }

  // Every start, pause and stop of a field's playback comes through here, so its recording falls silent here too.
  private clearWait(field: FieldControls): void {
    field.held = false;
    field.once = null;
    this.menus?.stopTake(field);
    if (field.wait !== null) {
      clearTimeout(field.wait);
      this.menus?.countdown(field, 0);
    }
    field.wait = null;
    field.ready?.();
    field.ready = null;
  }

  // The browser may pause by itself (another program takes the sound, a media key): the button says so, and plays on.
  // Rarely Chromium does so a few hundredths of a second after our own start: then it is started again, once.
  private onPaused(field: FieldControls, audio: HTMLAudioElement): void {
    const ours = field.held || field.wait !== null || field.ready !== null || audio.ended;
    if (field.audio !== audio || field.state !== "playing" || !audio.paused || ours) return;
    if (performance.now() - field.asked < JUST_STARTED_MS) {
      this.playAudio(field, audio);
      field.asked = -JUST_STARTED_MS;
    } else this.setPlayState(field, "paused");
  }

  private onEnded(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.audio !== audio) return;
    field.exhausted = true;
    this.passEnded(field, audio);
  }

  // A pass reached its end, the clip's or the selection's. Without repeat playback stops, with the cursor back at the
  // selection's start; with it the pass starts again there, or without one where Play began, after the field's pause (F-PLY-02).
  private passEnded(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.state !== "playing" || field.wait !== null) return; // or its end was seen already
    audio.pause();
    const { once } = field;
    if (once) {
      this.stopPlayback(field);
      once();
      return;
    }
    let repeats = field.repeat;
    const { passes } = field;
    if (repeats && passes && ++passes.done >= passes.of) {
      passes.done = 0;
      repeats = this.menus?.advance(field) ?? false; // the practice ends after the first marker's passes
    }
    const part = this.partial(field);
    if (part) this.mark(field).cursorMs = part.startMs;
    if (!repeats) {
      this.setPlayState(field, "stopped");
      return;
    }
    if (field.pause > 0) this.menus?.countdown(field, field.pause);
    field.wait = setTimeout(() => {
      this.clearWait(field);
      if (field.state !== "playing") return;
      this.playPass(field, audio);
      this.tick(field);
    }, field.pause * 1000);
  }

  // Another pass: of the selection, or from where Play began.
  private playPass(field: FieldControls, audio: HTMLAudioElement): void {
    const part = this.partial(field);
    field.windowEnd = part && part.endMs < (field.track?.duration_ms ?? 0) ? part.endMs : Infinity;
    this.playFrom(field, audio, part?.startMs ?? (this.mark(field).fromStart ? 0 : field.passStart), false);
  }

  // Why the clip does not play takes asking Anki's media server.
  private explainError(field: FieldControls, audio: HTMLAudioElement): void {
    this.stopPlayback(field);
    this.withMenus(field, (menus) => void menus.commands.explain(field, audio));
  }

  // The status line (F-STA-01): a spinner turns beside work in progress, and a coded error links to its
  // help page. ``said`` is what comes back after Graph and Redraw.
  setStatus(field: FieldControls, kind: StatusKind, text: string, more: { code?: string; title?: string } = {}): void {
    const { code, title = "" } = more;
    const busy = kind === "processing";
    if (!busy) field.said = code ? "" : text;
    field.status.classList.toggle("sae-spin", busy);
    field.status.dataset.kind = kind;
    field.status.textContent = code ? `${code}: ${text}` : text;
    field.status.title = title;
    this.menus?.working(field, busy);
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
    const { copied } = event;
    if (copied) this.withMenus(field, (menus) => menus.offerRemoval(field, copied));
    if (event.kind === "processing") return;
    if (this.analyzing === field || (this.drawing === field && this.busy !== field && event.kind === "error")) {
      // Graph or Redraw failed: the graph area stays, empty, and the button reads Redraw (F-TB-07).
      if (this.analyzing === field) this.analyzing = null;
      if (this.drawing === field) this.drawing = null;
      this.setGraphButton(field);
      this.loadMenus()?.graph(field);
    }
    this.unlock(field);
    this.drawNext();
  }

  // The user changed the field's audio by hand: follow it, but play only when asked (F-HIS-01). The picked file
  // stays picked where it moved, else the first is; Python sends every file's history next (SPEC C8).
  private applySource(field: FieldControls, event: SourceEvent): void {
    this.stopPlayback(field);
    this.showSounds(field, event.html);
    if (event.html !== undefined && !event.files.length) {
      this.release(field); // Python took its only sound out again (SPEC C18)
      this.fields.delete(field.ord);
      field.root.remove();
      return;
    }
    const picked = field.filename;
    const kept = picked !== null && event.files[field.file] === picked;
    field.files = event.files.slice();
    field.histories = field.files.map(emptyHistory);
    if (event.html === undefined) this.menus?.dropTake(field);
    this.select(field, kept ? field.file : Math.max(0, picked === null ? 0 : field.files.indexOf(picked)));
    if (this.busy !== field) this.setStatus(field, "info", "");
    this.follow(field);
  }

  // Anki leaves the input that has the caret as it is.
  private showSounds(field: FieldControls, html?: string): void {
    const container = field.root.previousElementSibling;
    if (html !== undefined && container?.contains(document.activeElement)) this.withMenus(field, (menus) => menus.showSounds(container, html));
  }

  private applyField(field: FieldControls, event: FieldEvent): void {
    if (event.file < field.files.length) {
      field.files[event.file] = event.filename;
      this.select(field, event.file);
    }
    this.showSounds(field, event.html);
    this.setStatus(field, "info", event.text ?? "");
    this.unlock(field);
    this.startPlayback(field, true, true); // play after an edit, undo or redo (F-PLY-03, F-HIS-01)
    this.follow(field);
  }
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
runtime.loadMs = performance.now() - loadStarted;
