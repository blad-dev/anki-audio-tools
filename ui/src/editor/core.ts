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
import { errorPage } from "./links";
import { NO_SEEK, Playback } from "./playback";
import {
  type AudioCopy,
  type FieldControls,
  type MenuHost,
  type MenuKind,
  type Menus,
  type MenusFactory,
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
const BY_ITSELF_MS = 50;
const FREE_MS = 200;
const TYPING_EVERY_MS = 500;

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

// Up to this length an Ogg clip gets a WAV copy to seek in.
const MAX_COPY_MS = 300_000; // a mono copy of 5 minutes takes 29 MB

class Runtime extends Playback implements MenuHost {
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
  private waiting: MountField[] = [];
  private observer: MutationObserver | null = null;
  // The previous note's toolbars, kept in the page until the new note claims them by field position.
  private spare = new Map<number, { root: HTMLElement; template: HTMLTemplateElement }>();
  // The split buttons' menus, once editor-lazy.js has arrived; ``lazy`` is its script while it loads, and
  // ``pending`` what the user asked of them meanwhile.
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
  private hearing = 0; // the timer of a card's sounds, and what follows the one that plays
  private heard: (() => void) | null = null;
  // What arrived before its field's toolbar: Python reads the history while the page loads, for one.
  private early: FieldEvent[] = [];
  private typedAt = -Infinity; // when Python last heard that the user types
  readonly timings: MountTiming[] = [];
  loadMs = 0;

  constructor() {
    super();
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
    this.configure(data);
    this.early = [];
    if (data.test && !this.test) {
      this.test = true;
      win.__snappyTest = win.__snappyTestApi?.(this);
    }
    const timing: MountTiming = { note: data.note, mountMs: 0, mountedAt: null };
    this.timings.push(timing);
    if (this.timings.length > 1000) this.timings.shift();
    this.waiting = data.fields.slice();
    if (data.hear) this.hear();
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

  /** Anki loaded the shown note once more, with the same sounds: all goes on, where Anki may have made fields anew. */
  again(): void {
    for (const { ord, root } of this.fields.values()) if (!root.isConnected) this.slot(ord)?.after(root);
  }

  /** A card was opened: its sounds play once, one after another (SPEC C57). Whatever the user does with playback ends it. */
  hear(looks = 40): void {
    clearTimeout(this.hearing);
    this.hearing = window.setTimeout(() => {
      const fields = Array.from(this.fields.values()).sort((one, other) => one.ord - other.ord);
      if (this.waiting.length && looks) return this.hear(looks - 1); // a slow page has not all its fields yet
      if (this.busy || fields.some((field) => field.state !== "stopped")) return;
      this.hearNext(fields.flatMap((field) => field.files.map((_, file) => ({ field, file }))));
    }, BY_ITSELF_MS);
  }

  private hearNext([next, ...rest]: { field: FieldControls; file: number }[]): void {
    if (!next || this.busy || !this.shows(next.field)) return;
    const { field, file } = next;
    this.pickFile(field, file); // the toolbar and the graph show what is heard
    this.heard = () => {
      if (document.querySelector(".sae-menu,.sae-popover")) return; // it is about this file
      if (rest[0]?.field !== field) this.pickFile(field, 0);
      this.hearNext(rest);
    };
    this.playOnce(field, this.heard);
  }

  private slot(ord: number): Element | null {
    return document.querySelector(`.field-container[data-index="${ord}"],#sae-${this.note}-${ord}`);
  }

  private configure(data: Partial<MountData>): void {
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
  }

  // Settings were saved: the toolbars get their new buttons; what is drawn, recorded, chosen and heard stays (F-TB-20).
  adopt(data: Partial<MountData>): void {
    const { quick, play, template, drawsGraphs } = this;
    this.configure(data);
    const next = this.quick;
    this.quick = quick;
    this.applyDefaults(next, this.play);
    if (this.template !== template) this.closeMenus();
    for (const field of this.fields.values()) {
      if (field.repeat === play.repeat) field.repeat = this.play.repeat;
      if (this.template !== template) this.newButtons(field);
      this.menus?.rebuild(field);
      if (this.drawsGraphs && !drawsGraphs) this.undrawn.push(field);
    }
    this.drawNext();
  }

  private newButtons(field: FieldControls): void {
    const { root } = field;
    const row = ":scope>:not(.sae-help,.sae-help~*)";
    root.querySelectorAll(row).forEach((node) => node.remove());
    root.prepend(...((this.template.content.firstElementChild as HTMLElement).cloneNode(true) as HTMLElement).querySelectorAll(row));
    this.closeHelp(root);
    this.syncPicker(field);
    this.graphButton(field);
    this.showPlayState(field);
    this.setLocked(field, this.busy !== null);
    this.menus?.syncTitles(field);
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
      if (this.waiting.some((item) => item.ord === event.ord)) this.early.push(event as FieldEvent);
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
      const container = this.slot(field.ord);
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
      for (const event of this.early) if (event.ord === field.ord) this.receive(event);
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
      }, BY_ITSELF_MS);
    }
    if (timing.mountMs) timing.mountMs += performance.now() - started;
  }

  private release(field: FieldControls): void {
    this.menus?.dropGraph(field); // first, so that nothing is brought up to date in it any more
    this.stopPlayback(field);
    this.dropCopy(field);
    const { audio } = field;
    if (!audio) return;
    audio.remove();
    // Frees the media player soon, not at the next collection, but not within the card switch (SPEC P1).
    setTimeout(() => {
      audio.removeAttribute("src");
      audio.load?.();
    }, FREE_MS);
  }

  private dispose(): void {
    clearTimeout(this.hearing);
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

  private closeHelp(root: HTMLElement): void {
    const help = root.querySelector(".sae-help-body");
    help?.previousElementSibling?.setAttribute("aria-expanded", "false");
    help?.remove();
  }

  // A kept toolbar back to its template state; playback and menus were already stopped and closed by dispose.
  private reset(field: FieldControls): void {
    const active = document.activeElement;
    if (active instanceof HTMLElement && field.root.contains(active)) active.blur();
    this.setLocked(field, false);
    field.root.querySelector(".sae-graph")?.remove();
    this.closeHelp(field.root);
    this.graphButton(field);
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

  protected prepare(field: FieldControls): HTMLAudioElement | null {
    if (field.filename === null) return field.audio;
    const media = mediaUrl(field.filename);
    const url = this.copyOf(field) ?? media;
    if (!field.audio) {
      const audio = (field.audio = document.createElement("audio"));
      audio.preload = "auto";
      audio.hidden = true;
      audio.addEventListener("ended", () => this.onEnded(field, audio));
      audio.addEventListener("pause", () => this.onPaused(field, audio));
      audio.addEventListener("timeupdate", () => this.untilWindowEnd(field, audio)); // frames stop in a hidden window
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

  protected setSource(field: FieldControls, audio: HTMLAudioElement, url: string): void {
    audio.setAttribute("src", url);
    audio.load?.();
    field.exhausted = false;
  }

  // The WAV copy of the field's Ogg clip once there is one.
  protected copyOf(field: FieldControls): string | null {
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
      this.withMenus(field, (menus) => menus.record(field, command));
    } else if (command === "graph") {
      if (!this.menus?.asks(field)) this.analyze(field, true);
    } else if (command === "settings") {
      this.send({ cmd: "settings", note: this.note, ord: field.ord });
    } else if (isRegion(command)) {
      this.withMenus(field, (menus) => menus.commands.cut(field, command));
    }
  }

  // The clip or its selected part once more, wherever playback and the cursor are (SPEC C58).
  playFromStart(field: FieldControls): void {
    if (!this.busy) this.startPlayback(field, true, false, true);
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
      this.graphButton(field);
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
      this.graphButton(field);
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

  private graphButton(field: FieldControls): void {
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
    this.graphButton(field);
    if (field.track === event) {
      this.loadMenus()?.graph(field);
      this.makeCopy(field); // after the drawing, which the user waits for (P5)
      if (field.state === "playing") this.tick(field);
      if (this.drawing === field) this.drawing = null;
      this.drawNext();
    } else if (asked) {
      this.follow(field); // its sound changed while the lock kept the new one waiting
    } else if (this.drawing === field && this.busy) {
      this.drawing = null; // likewise: its turn comes again after the lock
      field.graph = false;
      this.undrawn.unshift(field);
    }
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
    this.graphButton(field);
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
    clearTimeout(this.hearing);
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
    this.menus?.untip(); // the user has not moved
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

  // Why the clip does not play takes asking Anki's media server.
  protected explainError(field: FieldControls, audio: HTMLAudioElement): void {
    const { once } = field;
    this.stopPlayback(field);
    this.withMenus(field, (menus) => void menus.commands.explain(field, audio));
    if (once && once === this.heard) once(); // the card's next sound may be there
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
    if (event.aside && this.busy === field) return;
    this.setStatus(field, event.kind, event.text, { code: event.code, title: event.title });
    const { copied } = event;
    if (copied) this.withMenus(field, (menus) => menus.offerRemoval(field, copied));
    if (event.kind === "processing" || event.aside) return;
    if (this.analyzing === field || (this.drawing === field && this.busy !== field && event.kind === "error")) {
      // Graph or Redraw failed: the graph area stays, empty, and the button reads Redraw (F-TB-07).
      if (this.analyzing === field) this.analyzing = null;
      if (this.drawing === field) this.drawing = null;
      this.graphButton(field);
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
      this.undrawn = this.undrawn.filter((each) => each !== field);
      this.skipDrawing(field);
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
    if (field.filename === null) this.skipDrawing(field);
  }

  // Its sound is gone, and with it the graph that was being drawn by itself.
  private skipDrawing(field: FieldControls): void {
    if (this.drawing === field) this.drawing = null;
    this.drawNext();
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
