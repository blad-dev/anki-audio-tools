// editor-core.js: loaded once per editor webview from /_addons/<package>/web/ (SPEC §5.3).
//
// Python's bootstrap calls window.__snappy.mount(data) for every note (or queues data in
// window.__snappyQ until this script has loaded). Mounting is synchronous: the toolbar is
// cloned from one pre-parsed <template>, and one delegated listener per document handles
// every control. Python answers edits through window.__snappy.receive(event).
import type {
  BridgeCommand,
  BridgeEvent,
  EditOp,
  ConvertFormat,
  ShareTarget,
  FieldEvent,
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

const loadStarted = performance.now();
let loadMs = 0;

const TEXT = {
  play: "Play",
  pause: "Pause",
  playTitle: "Play or pause the current audio",
  playMenu: "Play quick settings",
  repeat: "Repeat",
  repeatTitle: "Repeat selected region, or the whole graph when no region is selected.",
  repeatPause: "Pause between repeats",
  processing: "Processing...",
  missing: "The referenced audio file was not found in Anki's media folder.",
  unsupported: "This audio format cannot be played in Snappy Audio Editor.",
  unsupportedAfterEdit: "The edited audio format cannot be played in Snappy Audio Editor.",
  unavailable: "Browser audio is unavailable.",
  noAudio: "AQE-MEDIA-001: The field no longer has audio.",
  saveDefaults: "Promote these settings to default",
  convertToMp3: "Convert to MP3",
};
const MAX_REPEAT_PAUSE = 10;

// The undo and redo split buttons (F-TB-19): label, tooltip, and the reason shown while disabled.
const HISTORY: Readonly<Record<HistoryDirection, readonly [string, string, string]>> = {
  undo: ["Undo", "Undo the last action and restore the previous file", "Nothing to undo yet"],
  redo: ["Redo", "Redo the last undone action and restore the next file", "Nothing to redo yet"],
};

// Label, tooltip and icon of each toolbar button, in toolbar order (the original's texts and icons, F-TB-01).
const BUTTONS: Readonly<Record<ToolbarCommand, readonly [string, string, IconName]>> = {
  play: [TEXT.play, TEXT.playTitle, "play"],
  "show-file": ["Folder", "Show the current audio file in its folder", "folder-open"],
  share: ["Share", "Share this file online and copy the link to the clipboard", "share"],
  slower: ["Slower", "Create a new file with slower audio", "snail"],
  faster: ["Faster", "Create a new file with faster audio", "hare"],
  "volume-down": ["Volume -", "Create a new file with quieter audio", "volume-1"],
  "volume-up": ["Volume +", "Create a new file with louder audio", "volume-2"],
  convert: ["Convert", convertTitle("source"), "file-audio"],
  undo: [HISTORY.undo[0], HISTORY.undo[2], "undo-2"],
  redo: [HISTORY.redo[0], HISTORY.redo[2], "redo-2"],
};
const ALL_TEXT: ToolbarButton[] = (Object.keys(BUTTONS) as ToolbarCommand[]).map((command) => ({ command, mode: "text" }));

type QuickKind = "speed" | "volume";

// The Convert popover's formats (F-TB-11): the original's labels and descriptions; "source" is the Settings-only
// "Same as source", which converts nothing.
const FORMATS: ReadonlyArray<readonly [ConvertFormat, string]> = [
  ["mp3", "Most portable. Guaranteed to work in AnkiMobile and broadly supported everywhere."],
  ["m4a", "Small modern file with good quality, especially on Apple devices."],
  ["wav", "Uncompressed and large. Best for temporary editing, not daily review media."],
  ["flac", "Lossless and smaller than WAV. Good for archiving, but less portable than MP3."],
];

function formatLabel(format: ConvertFormat): string {
  return format === "source" ? "Same as source" : format.toUpperCase();
}

function convertTitle(format: ConvertFormat): string {
  return `Create a new ${formatLabel(format)} file`;
}

const SHARE_NAMES: Readonly<Record<ShareTarget, string>> = { catbox: "Catbox", litterbox: "Litterbox" };

// The popovers that pick one value from a list (F-TB-09, F-TB-11): the original's texts. A run button
// does what the split's primary button does.
type ChoiceKind = "convert" | "share";
interface ChoiceSpec {
  key: "output_format" | "share_target";
  title: string;
  description: string;
  options: ReadonlyArray<readonly [string, string, string]>; // value, label, tooltip
  run: string;
}
const CHOICES: Readonly<Record<ChoiceKind, ChoiceSpec>> = {
  convert: {
    key: "output_format",
    title: "Convert",
    description: "Converts to a different format.",
    options: FORMATS.map(([format, tooltip]) => [format, formatLabel(format), tooltip] as const),
    run: "Run",
  },
  share: {
    key: "share_target",
    title: "Share",
    description: "Share this file online. The link will be copied to the clipboard.",
    options: [
      ["catbox", "Catbox", "Permanent public upload while the Catbox service keeps it available.\nUse this when you want a link that should last."],
      ["litterbox", "Litterbox (3 days)", "Temporary public upload that expires after about 3 days.\nUse this for quick sharing when the link does not need to last."],
    ],
    run: "Upload and copy link",
  },
};

function isChoice(kind: string | undefined): kind is ChoiceKind {
  return kind === "convert" || kind === "share";
}

// The Speed and Volume popovers (F-TB-16, F-TB-17): the ranges of the original's Settings fields.
interface QuickSpec {
  key: "speed_step" | "volume_step_db";
  title: string;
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
    key: "speed_step",
    title: "Speed",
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
    key: "volume_step_db",
    title: "Volume",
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
const QUICK_OF: Readonly<Record<EditOp, QuickKind>> = { slower: "speed", faster: "speed", "volume-down": "volume", "volume-up": "volume" };
const DEFAULT_QUICK: QuickSettings = { speed_step: 1.5, volume_step_db: 15, output_format: "source", share_target: "litterbox" };

type PlayState = "stopped" | "playing" | "paused";
type MenuKind = HistoryDirection | "play" | QuickKind | ChoiceKind;

function isEdit(command: string | undefined): command is EditOp {
  return command !== undefined && Object.prototype.hasOwnProperty.call(QUICK_OF, command);
}

function isMenuKind(kind: string | undefined): kind is MenuKind {
  return kind === "undo" || kind === "redo" || kind === "play" || kind === "speed" || kind === "volume" || isChoice(kind);
}

function clampQuick(spec: QuickSpec, value: number): number {
  return Math.min(spec.max, Math.max(spec.min, Math.round(value * 100) / 100));
}

interface FieldControls {
  ord: number;
  filename: string | null; // null: the user removed the field's audio by hand
  root: HTMLElement;
  status: HTMLElement;
  audio: HTMLAudioElement | null;
  history: Record<HistoryDirection, string[]>;
  // Playback (F-PLY-01..03): Repeat and its pause are this field's own, from the Play menu (F-TB-06).
  state: PlayState;
  repeat: boolean;
  pause: number;
  wait: ReturnType<typeof setTimeout> | null;
  afterEdit: boolean;
  exhausted: boolean;
  recover: HTMLButtonElement | null; // Convert to MP3 for a file the page cannot play (F-PLY-05)
}

interface OpenMenu {
  field: FieldControls;
  kind: MenuKind;
  node: HTMLElement;
}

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
  pycmd?: Pycmd;
};

const win = window as SnappyWindow;

function mediaUrl(filename: string): string {
  return encodeURIComponent(filename).replace(/%2F/g, "/");
}

// Every element is cloned and laid out on each note switch (P1), so a button holds just its text, or just its
// icon with the label as its accessible name.
function commandButton({ command, mode }: ToolbarButton): string {
  const [label, title, iconName] = BUTTONS[command];
  const disabled = command === "undo" || command === "redo" ? " disabled" : "";
  // aria-label before disabled, as a kept toolbar's reset writes them (see reset).
  const named = mode === "icon" ? ` aria-label="${label}"` : "";
  return `<button type="button" class="sae-button" data-sae-command="${command}" title="${title}"${named}${disabled}>${mode === "icon" ? icon(iconName) : label}</button>`;
}

function toggleButton(kind: MenuKind, popup: "menu" | "dialog", ariaLabel: string, title: string): string {
  return (
    `<button type="button" class="sae-button sae-split-toggle" data-sae-menu="${kind}" aria-haspopup="${popup}" aria-expanded="false" ` +
    `aria-label="${ariaLabel}" title="${title}">${icon("chevron-down")}</button>`
  );
}

// One template per toolbar configuration; every mount clones it (P1). Slower+Faster and Volume -/+ share a
// popover (F-TB-16, F-TB-17); Play, Undo and Redo are split buttons of their own (F-TB-06, F-TB-19).
function createTemplate(toolbar: readonly ToolbarButton[]): HTMLTemplateElement {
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
      const title = QUICK[kind].title;
      html += `<span class="sae-split" data-sae-split="${kind}">${group}${toggleButton(kind, "dialog", `${title} quick settings`, `${title} quick settings.`)}</span>`;
    } else if (command === "play") {
      html += `<span class="sae-split" data-sae-split="play">${commandButton(item)}${toggleButton("play", "menu", TEXT.playMenu, `${TEXT.playMenu}.`)}</span>`;
    } else if (isChoice(command)) {
      const label = `${CHOICES[command].title} quick settings`;
      html += `<span class="sae-split" data-sae-split="${command}">${commandButton(item)}${toggleButton(command, "dialog", label, `${label}.`)}</span>`;
    } else if (command === "show-file") {
      html += commandButton(item);
    } else {
      const label = `${HISTORY[command][0]} history`;
      html += `<span class="sae-split" data-sae-split="${command}">${commandButton(item)}${toggleButton(command, "menu", label, label)}</span>`;
    }
  }
  const template = document.createElement("template");
  template.innerHTML = `<div class="sae-controls" role="toolbar">${html}<span class="sae-status" role="status" aria-live="polite"></span></div>`;
  return template;
}

const STYLE =
  ".sae-controls{display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin:4px 0 10px;padding:4px 6px;" +
  "border:1px solid var(--border,#999);border-radius:10px}" +
  '.sae-controls[data-busy="true"]{border-style:dashed}' +
  ".sae-button{font:inherit;font-size:12px;padding:2px 8px;border-radius:4px;cursor:pointer;" +
  "border:1px solid var(--border,#999);background:var(--button-bg,transparent);color:var(--fg,inherit)}" +
  ".sae-button:disabled{opacity:.45;cursor:not-allowed}" +
  ".sae-status{font-size:12px;color:var(--fg-subtle,#666)}" +
  '.sae-status[data-kind="error"]{color:var(--accent-danger,#c00)}' +
  ".sae-button>svg,.sae-pop-button>svg{display:block}" +
  ".sae-split{display:inline-flex}" +
  ".sae-split>.sae-button:not(:last-of-type){border-top-right-radius:0;border-bottom-right-radius:0}" +
  ".sae-split>.sae-button:not(:first-of-type){border-left:0;border-top-left-radius:0;border-bottom-left-radius:0}" +
  ".sae-split-toggle{padding:2px 3px}" +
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
  ".sae-pop-button{font:inherit;font-size:12px;display:inline-flex;align-items:center;padding:2px 8px;border-radius:4px;cursor:pointer;" +
  "border:1px solid var(--border,#999);background:var(--button-bg,transparent);color:var(--fg,inherit)}" +
  '.sae-pop-button[aria-pressed="true"]{background:var(--button-hover-bg,rgba(128,128,128,.25))}';

class Runtime {
  private templates = new Map<string, HTMLTemplateElement>();
  private template = this.templateFor(ALL_TEXT);
  private note = "";
  private play: PlaySettings = { repeat: true, pause: 0 };
  private quick: QuickSettings = DEFAULT_QUICK;
  // The values each field position set in its popovers; they outlive the note, as in the original.
  private local = new Map<number, Partial<QuickSettings>>();
  private test = false;
  private fields = new Map<number, FieldControls>();
  private waiting: MountField[] = [];
  private observer: MutationObserver | null = null;
  // The previous note's toolbars, kept in the page until the new note claims them by field position.
  private spare = new Map<number, { root: HTMLElement; template: HTMLTemplateElement }>();
  private menu: OpenMenu | null = null;
  // The field whose command Python is working on: one operation at a time locks every field (F-OPS-22).
  private busy: FieldControls | null = null;
  // History that arrived before its field mounted (Python reads it on a worker while the page loads).
  private early = new Map<number, HistoryEvent>();
  readonly timings: MountTiming[] = [];

  constructor() {
    document.addEventListener("click", (event) => this.onClick(event), true);
    document.addEventListener("pointerover", (event) => this.prepareFrom(event.target));
    document.addEventListener("focusin", (event) => this.prepareFrom(event.target));
    document.addEventListener("keydown", (event) => this.onKeyDown(event), true);
    document.addEventListener("change", (event) => this.onChange(event));
    document.addEventListener("input", (event) => this.onInput(event));
    const place = () => this.menu && this.placeMenu();
    document.addEventListener("scroll", place, { capture: true, passive: true });
    window.addEventListener("resize", place, { passive: true });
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
    this.template = this.templateFor(data.toolbar ?? ALL_TEXT);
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
      this.applyDefaults(event.quick);
      return;
    }
    const field = this.fields.get(event.ord);
    if (!field) {
      if (event.type === "history" && this.waiting.some((item) => item.ord === event.ord)) this.early.set(event.ord, event);
      return;
    }
    if (event.type === "field") {
      this.applyField(field, event);
    } else if (event.type === "history") {
      this.applyHistory(field, event);
    } else if (event.type === "source") {
      this.applySource(field, event);
    } else {
      this.applyStatus(field, event);
    }
  }

  private templateFor(toolbar: readonly ToolbarButton[]): HTMLTemplateElement {
    const key = toolbar.map((item) => `${item.command}:${item.mode}`).join(",");
    let template = this.templates.get(key);
    if (!template) {
      template = createTemplate(toolbar);
      this.templates.set(key, template);
    }
    return template;
  }

  private quickValue<K extends QuickKey>(ord: number, key: K): QuickSettings[K] {
    return this.local.get(ord)?.[key] ?? this.quick[key];
  }

  private setLocal<K extends QuickKey>(ord: number, key: K, value: QuickSettings[K]): void {
    const values = this.local.get(ord) ?? {};
    values[key] = value;
    this.local.set(ord, values);
  }

  // The Convert button names the field's format (F-TB-11); written only when it changed (P1).
  private syncTitles(field: FieldControls): void {
    const convert = field.root.querySelector<HTMLButtonElement>('[data-sae-command="convert"]');
    const title = convertTitle(this.quickValue(field.ord, "output_format"));
    if (convert && convert.title !== title) convert.title = title;
  }

  // New defaults reach every field position that has not set its own value (F-SPL-06); a value equal to the
  // new default is no longer the field's own.
  private applyDefaults(quick: QuickSettings): void {
    quick = { ...DEFAULT_QUICK, ...quick };
    this.quick = quick;
    for (const values of this.local.values()) {
      for (const key of Object.keys(values) as QuickKey[]) {
        if (values[key] === quick[key]) delete values[key];
      }
    }
    if (this.menu && this.menu.kind in QUICK) this.syncQuick(this.menu);
    if (isChoice(this.menu?.kind)) this.syncChoice(this.menu!);
    for (const field of this.fields.values()) this.syncTitles(field);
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
      root.dataset.saeSource = field.filename;
      const controls: FieldControls = {
        ord: field.ord,
        filename: field.filename,
        root,
        status: root.querySelector(".sae-status") as HTMLElement,
        audio: null,
        history: { undo: [], redo: [] },
        state: "stopped",
        repeat: this.play.repeat,
        pause: this.play.pause,
        wait: null,
        afterEdit: false,
        exhausted: false,
        recover: null,
      };
      this.fields.set(field.ord, controls);
      if (kept) this.reset(controls);
      this.syncTitles(controls);
      if (this.busy) this.setLocked(controls, true);
      const early = this.early.get(field.ord);
      if (early) this.applyHistory(controls, early);
    }
    this.waiting = still;
    if (!still.length) {
      for (const spare of this.spare.values()) spare.root.remove();
      this.spare.clear();
      this.observer?.disconnect();
      this.observer = null;
    }
    if (this.fields.size && timing.mountedAt === null) timing.mountedAt = performance.now();
    if (timing.mountMs) timing.mountMs += performance.now() - started;
  }

  private dispose(): void {
    this.closeMenu(false);
    this.busy = null;
    this.observer?.disconnect();
    this.observer = null;
    for (const field of this.fields.values()) {
      this.stopPlayback(field);
      field.recover?.remove();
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
    delete field.status.dataset.kind;
    field.status.textContent = "";
    field.status.removeAttribute("title");
  }

  private fieldFor(target: EventTarget | null): FieldControls | null {
    const root = target instanceof Element ? target.closest<HTMLElement>(".sae-controls") : null;
    if (!root) return null;
    const field = this.fields.get(Number(root.dataset.saeOrd));
    return field && field.root === root ? field : null;
  }

  private prepareFrom(target: EventTarget | null): void {
    const field = this.fieldFor(target);
    if (field) this.prepare(field);
  }

  private prepare(field: FieldControls): HTMLAudioElement | null {
    if (field.filename === null) return field.audio;
    const url = mediaUrl(field.filename);
    if (!field.audio) {
      const audio = (field.audio = document.createElement("audio"));
      audio.preload = "auto";
      audio.hidden = true;
      audio.addEventListener("ended", () => this.onEnded(field, audio));
      audio.addEventListener("error", () => {
        if (field.state === "playing") void this.explainError(field, audio);
      });
      field.root.appendChild(audio);
    }
    if (field.audio.getAttribute("src") !== url) {
      field.audio.setAttribute("src", url);
      field.audio.load?.();
      field.exhausted = false;
    }
    return field.audio;
  }

  private onClick(event: Event): void {
    const target = event.target instanceof Element ? event.target : null;
    const button =
      target?.closest<HTMLButtonElement>(
        "[data-sae-command],[data-sae-menu],[data-sae-history],[data-sae-repeat],[data-sae-preset],[data-sae-run],[data-sae-save]," +
          "[data-sae-choice],[data-sae-recover]",
      ) ?? null;
    const menuKind = button?.dataset.saeMenu;
    const inMenu = !!this.menu && !!target && (this.menu.node.contains(target) || !!this.toggleOf(this.menu)?.contains(target));
    if (this.menu && !inMenu) this.closeMenu(false);
    if (!button) return;
    const field = this.fieldFor(button);
    if (!field || button.disabled || this.busy) return;
    event.preventDefault();
    if (isMenuKind(menuKind)) {
      if (this.menu) {
        this.closeMenu(false);
      } else {
        this.openMenu(field, menuKind);
      }
      return;
    }
    if (this.menu && button.dataset.saePreset !== undefined) {
      this.setQuick(this.menu, Number(button.dataset.saePreset), null);
      return;
    }
    const choice = button.dataset.saeChoice;
    if (this.menu && isChoice(this.menu.kind) && choice !== undefined) {
      this.setLocal(field.ord, CHOICES[this.menu.kind].key, choice as never);
      this.syncTitles(field);
      this.syncChoice(this.menu);
      return;
    }
    if (button.dataset.saeSave !== undefined && this.menu) {
      const kind = this.menu.kind;
      const key = isChoice(kind) ? CHOICES[kind].key : QUICK[kind as QuickKind].key;
      this.send({ cmd: "defaults", note: this.note, ord: field.ord, key, value: this.quickValue(field.ord, key) });
      return;
    }
    if (button.dataset.saeRecover !== undefined) {
      this.startConvert(field, "mp3", button.dataset.saeRecover);
      return;
    }
    const run = button.dataset.saeRun;
    if (isEdit(run)) {
      this.startEdit(field, run);
      return;
    }
    if (isChoice(run)) {
      this.runChoice(field, run);
      return;
    }
    if (button.dataset.saeRepeat !== undefined) {
      field.repeat = !field.repeat;
      button.setAttribute("aria-checked", String(field.repeat));
      return;
    }
    const history = button.dataset.saeHistory;
    if (history === "undo" || history === "redo") {
      this.closeMenu(false);
      this.sendHistory(field, history, Number(button.dataset.saeSteps));
      return;
    }
    const command = button.dataset.saeCommand;
    if (command === "undo" || command === "redo") {
      this.sendHistory(field, command, 1);
    } else if (command === "play") {
      if (field.state === "playing") {
        this.pausePlayback(field);
      } else {
        this.startPlayback(field, field.state === "stopped", false);
      }
    } else if (isEdit(command)) {
      this.startEdit(field, command);
    } else if (isChoice(command)) {
      this.runChoice(field, command);
    } else if (command === "show-file") {
      this.send({ cmd: "reveal", note: this.note, ord: field.ord });
    }
  }

  private send(command: BridgeCommand): void {
    win.pycmd?.("snappy:" + JSON.stringify(command));
  }

  // An edit carries the field's own Speed or Volume value (F-SPL-01); Python clamps it again (F-SPL-03).
  private startEdit(field: FieldControls, op: EditOp): void {
    this.lock(field);
    this.setStatus(field, "processing", TEXT.processing);
    this.send({ cmd: "edit", note: this.note, ord: field.ord, op, value: this.quickValue(field.ord, QUICK[QUICK_OF[op]].key) });
  }

  private runChoice(field: FieldControls, kind: ChoiceKind): void {
    if (kind === "convert") {
      this.startConvert(field, this.quickValue(field.ord, "output_format"));
      return;
    }
    const target = this.quickValue(field.ord, "share_target");
    this.lock(field);
    this.setStatus(field, "processing", `Sharing to ${SHARE_NAMES[target]}...`);
    this.send({ cmd: "share", note: this.note, ord: field.ord, target });
  }

  // ``source``: the file the page could not play, so Python converts nothing if the field moved on (F-PLY-05).
  private startConvert(field: FieldControls, format: ConvertFormat, source?: string): void {
    this.lock(field);
    this.setStatus(field, "processing", `Converting to ${formatLabel(format)}...`);
    this.send(source === undefined
      ? { cmd: "convert", note: this.note, ord: field.ord, format }
      : { cmd: "convert", note: this.note, ord: field.ord, format, source });
  }

  private sendHistory(field: FieldControls, direction: HistoryDirection, steps: number): void {
    this.lock(field);
    this.send({ cmd: "history", note: this.note, ord: field.ord, direction, steps });
  }

  // Dispatching stops playback, closes the menu and disables every field's controls (F-OPS-22).
  private lock(field: FieldControls): void {
    this.busy = field;
    this.closeMenu(false);
    for (const each of this.fields.values()) {
      this.stopPlayback(each);
      this.setLocked(each, true);
    }
  }

  // Only the busy field's result or final status ends the lock.
  private unlock(field: FieldControls): void {
    if (this.busy !== field) return;
    this.busy = null;
    for (const each of this.fields.values()) this.setLocked(each, false);
  }

  private setLocked(field: FieldControls, locked: boolean): void {
    if (locked) {
      field.root.dataset.busy = "true";
    } else {
      delete field.root.dataset.busy;
    }
    field.root.querySelectorAll<HTMLButtonElement>("button").forEach((node) => {
      node.disabled = locked;
    });
    if (!locked) this.updateHistoryButtons(field);
  }

  private updateHistoryButtons(field: FieldControls): void {
    for (const direction of ["undo", "redo"] as const) {
      const node = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${direction}"]`);
      if (!node) continue;
      const empty = field.history[direction].length === 0;
      node.disabled = !!this.busy || empty;
      node.title = HISTORY[direction][empty ? 2 : 1];
    }
  }

  private applyHistory(field: FieldControls, event: HistoryEvent): void {
    field.history = { undo: event.undo, redo: event.redo };
    this.updateHistoryButtons(field);
    if (this.menu?.field === field && (this.menu.kind === "undo" || this.menu.kind === "redo")) this.fillMenu(this.menu);
  }

  private toggleOf(menu: OpenMenu): HTMLButtonElement | null {
    return menu.field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${menu.kind}"]`);
  }

  private openMenu(field: FieldControls, kind: MenuKind): void {
    const toggle = field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${kind}"]`);
    if (!toggle) return;
    const node = document.createElement("div");
    node.className = "sae-menu";
    node.setAttribute("role", kind === "speed" || kind === "volume" || isChoice(kind) ? "dialog" : "menu");
    node.setAttribute("aria-label", toggle.getAttribute("aria-label") ?? "");
    toggle.after(node);
    toggle.setAttribute("aria-expanded", "true");
    this.menu = { field, kind, node };
    this.fillMenu(this.menu);
    this.placeMenu();
    node.querySelector<HTMLElement>("[role^=menuitem],input")?.focus();
  }

  // Fixed, not absolute: Anki's field list scrolls (overflow:auto) and would cut a menu off at the last field.
  // Below its split button, or above it when only there is room; kept beside the button while the page scrolls.
  private placeMenu(): void {
    const menu = this.menu;
    const split = menu?.node.parentElement;
    if (!menu || !split) return;
    const anchor = split.getBoundingClientRect();
    const { width, height } = menu.node.getBoundingClientRect();
    const below = innerHeight - anchor.bottom - 2;
    const top = height > below && anchor.top - 2 > below ? anchor.top - 2 - height : anchor.bottom + 2;
    menu.node.style.top = `${Math.max(0, top)}px`;
    menu.node.style.left = `${Math.max(0, Math.min(anchor.left, innerWidth - width))}px`;
  }

  private fillMenu(menu: OpenMenu): void {
    const field = menu.field;
    const item = (role: string, text: string): HTMLButtonElement => {
      const node = document.createElement("button");
      node.type = "button";
      node.className = "sae-menu-item";
      node.setAttribute("role", role);
      node.textContent = text;
      return node;
    };
    const kind = menu.kind;
    if (kind === "speed" || kind === "volume") {
      this.fillQuick(menu, kind);
      return;
    }
    if (isChoice(kind)) {
      this.fillChoice(menu, kind, item);
      return;
    }
    if (kind !== "play") {
      menu.node.replaceChildren(
        ...field.history[kind].map((label, index) => {
          const node = item("menuitem", label);
          node.dataset.saeHistory = kind;
          node.dataset.saeSteps = String(index + 1);
          return node;
        }),
      );
      return;
    }
    const repeat = item("menuitemcheckbox", TEXT.repeat);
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
    title.textContent = spec.title;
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
  private fillChoice(menu: OpenMenu, kind: ChoiceKind, item: (role: string, text: string) => HTMLButtonElement): void {
    const spec = CHOICES[kind];
    const id = (name: string): string => `sae-split-${menu.field.ord}-${kind}-${name}`;
    const head = document.createElement("div");
    head.className = "sae-pop-head";
    const title = document.createElement("strong");
    title.textContent = spec.title;
    head.append(title, this.saveButton(id("save-default")));
    const description = document.createElement("p");
    description.className = "sae-pop-desc";
    description.textContent = spec.description;
    const options = spec.options.map(([value, label, tooltip]) => {
      const node = item("menuitemradio", label);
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
    menu.node.replaceChildren(head, description, ...options, runs);
    this.syncChoice(menu);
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

  // The checked value, and the run button's tooltip: the primary button's (F-TB-11).
  private syncChoice(menu: OpenMenu): void {
    const kind = menu.kind as ChoiceKind;
    const value = this.quickValue(menu.field.ord, CHOICES[kind].key);
    menu.node.querySelectorAll<HTMLElement>("[data-sae-choice]").forEach((node) => {
      node.setAttribute("aria-checked", String(node.dataset.saeChoice === value));
    });
    const run = menu.node.querySelector<HTMLElement>("[data-sae-run]");
    if (run) run.title = kind === "convert" ? convertTitle(value as ConvertFormat) : BUTTONS.share[1];
  }

  // Shows the field's value in the popover's controls, except ``typing``, which keeps what the user typed.
  private syncQuick(menu: OpenMenu, typing: HTMLInputElement | null = null): void {
    const spec = QUICK[menu.kind as QuickKind];
    const value = this.quickValue(menu.field.ord, spec.key);
    menu.node.querySelectorAll<HTMLInputElement>("[data-sae-quick]").forEach((input) => {
      if (input !== typing) input.value = String(value);
    });
    menu.node.querySelectorAll<HTMLElement>("[data-sae-preset]").forEach((node) => {
      node.setAttribute("aria-pressed", String(Number(node.dataset.saePreset) === value));
    });
  }

  private setQuick(menu: OpenMenu, raw: number, typing: HTMLInputElement | null): void {
    const spec = QUICK[menu.kind as QuickKind];
    if (!Number.isFinite(raw)) return;
    this.setLocal(menu.field.ord, spec.key, clampQuick(spec, raw));
    this.syncQuick(menu, typing);
  }

  private onInput(event: Event): void {
    const input = event.target instanceof HTMLInputElement ? event.target : null;
    const menu = this.menu;
    if (!input || input.dataset.saeQuick === undefined || !menu?.node.contains(input) || input.value.trim() === "") return;
    this.setQuick(menu, Number(input.value), input);
  }

  private onChange(event: Event): void {
    const target = event.target instanceof HTMLInputElement ? event.target : null;
    if (target?.dataset.saeQuick !== undefined && this.menu?.node.contains(target)) {
      this.syncQuick(this.menu); // typing ended: show the clamped value
      return;
    }
    const input = target?.dataset.saeRepeatPause !== undefined ? target : null;
    const field = input ? this.fieldFor(input) : null;
    if (!input || !field) return;
    const value = Number(input.value);
    field.pause = Number.isFinite(value) ? Math.round(Math.min(MAX_REPEAT_PAUSE, Math.max(0, value)) * 10) / 10 : 0;
    input.value = String(field.pause);
  }

  private setPlayState(field: FieldControls, state: PlayState): void {
    if (field.state === state) return;
    field.state = state;
    const button = field.root.querySelector<HTMLButtonElement>('[data-sae-command="play"]');
    if (!button) return;
    const label = state === "playing" ? TEXT.pause : TEXT.play;
    if (button.hasAttribute("aria-label")) {
      button.setAttribute("aria-label", label);
      button.innerHTML = icon(state === "playing" ? "pause" : "play");
    } else {
      button.textContent = label;
    }
  }

  private startPlayback(field: FieldControls, fromStart: boolean, afterEdit: boolean): void {
    const audio = this.prepare(field);
    this.clearWait(field);
    if (field.filename === null || !audio) {
      this.setStatus(field, "error", TEXT.noAudio);
      return;
    }
    field.afterEdit = afterEdit;
    if (audio.error) {
      void this.explainError(field, audio);
      return;
    }
    if (fromStart) this.rewind(field, audio);
    this.setPlayState(field, "playing");
    this.playAudio(field, audio);
  }

  // A clip played to its end is reloaded before it plays again: Qt WebEngine can't replay it from Anki's media
  // server. A fresh or reloaded source is at 0 already, and seeking before its metadata loads breaks Ogg playback.
  private rewind(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.exhausted) {
      field.exhausted = false;
      audio.load?.();
    } else if (audio.currentTime !== 0) {
      audio.currentTime = 0;
    }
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
    if (field.wait !== null) clearTimeout(field.wait);
    field.wait = null;
  }

  // Repeat replays the whole clip after the field's pause; the button reads Pause while it waits (F-PLY-02).
  private onEnded(field: FieldControls, audio: HTMLAudioElement): void {
    if (field.audio !== audio) return;
    field.exhausted = true;
    if (field.state !== "playing") return;
    if (!field.repeat) {
      this.setPlayState(field, "stopped");
      return;
    }
    field.wait = setTimeout(() => {
      field.wait = null;
      if (field.state !== "playing") return;
      this.rewind(field, audio);
      this.playAudio(field, audio);
    }, field.pause * 1000);
  }

  // A missing file answers 404 from Anki's media server; anything else is the format or the browser.
  private async explainError(field: FieldControls, audio: HTMLAudioElement): Promise<void> {
    this.stopPlayback(field);
    const src = audio.getAttribute("src") ?? "";
    const mediaError = audio.error?.code ?? 0;
    let missing = false;
    try {
      missing = (await fetch(src, { method: "HEAD" })).status === 404;
    } catch {
      // unknown: treat it as the browser's
    }
    if (this.fields.get(field.ord) !== field || audio.getAttribute("src") !== src) return;
    const unsupported = mediaError === 3 || mediaError === 4;
    if (missing) {
      this.setStatus(field, "error", `AQE-MEDIA-002: ${TEXT.missing}`);
    } else if (unsupported) {
      this.setStatus(field, "error", `AQE-PLAYBACK-002: ${field.afterEdit ? TEXT.unsupportedAfterEdit : TEXT.unsupported}`);
      if (field.filename !== null) this.offerMp3(field, field.filename);
    } else {
      this.setStatus(field, "error", TEXT.unavailable);
    }
  }

  private offerMp3(field: FieldControls, filename: string): void {
    const action = document.createElement("button");
    action.type = "button";
    action.className = "sae-button sae-recover";
    action.textContent = TEXT.convertToMp3;
    action.dataset.saeRecover = filename;
    action.dataset.testid = `sae-convert-to-mp3-${field.ord}`;
    action.disabled = this.busy !== null;
    field.status.after(action);
    field.recover = action;
  }

  private closeMenu(refocus: boolean): void {
    const menu = this.menu;
    if (!menu) return;
    this.menu = null;
    menu.node.remove();
    const toggle = this.toggleOf(menu);
    toggle?.setAttribute("aria-expanded", "false");
    if (refocus) toggle?.focus();
  }

  private onKeyDown(event: KeyboardEvent): void {
    const menu = this.menu;
    if (!menu) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      this.closeMenu(true);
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

  private setStatus(field: FieldControls, kind: StatusKind, text: string, title = ""): void {
    field.recover?.remove();
    field.recover = null;
    field.status.dataset.kind = kind;
    field.status.textContent = text;
    field.status.title = title;
  }

  private applyStatus(field: FieldControls, event: StatusEvent): void {
    this.setStatus(field, event.kind, event.code ? `${event.code}: ${event.text}` : event.text, event.title);
    if (event.kind !== "processing") this.unlock(field);
  }

  // The user changed the field's audio by hand: follow it, but play only when asked (F-HIS-01).
  private applySource(field: FieldControls, event: SourceEvent): void {
    this.stopPlayback(field);
    field.filename = event.filename;
    if (event.filename === null) {
      delete field.root.dataset.saeSource;
    } else {
      field.root.dataset.saeSource = event.filename;
    }
    if (this.busy !== field) this.setStatus(field, "info", "");
  }

  private applyField(field: FieldControls, event: FieldEvent): void {
    field.filename = event.filename;
    field.root.dataset.saeSource = event.filename;
    this.setStatus(field, "info", event.text ?? "");
    this.unlock(field);
    this.startPlayback(field, true, true); // play after an edit, undo or redo (F-PLY-03, F-HIS-01)
  }
}

interface TestApi {
  loadMs: number;
  timings: MountTiming[];
  playing(ord: number): boolean;
  audio(ord: number): HTMLAudioElement | null;
  playback(ord: number): { state: PlayState; repeat: boolean; pause: number; label: string; src: string | null } | null;
}

function createTestApi(runtime: Runtime): TestApi {
  const fields = (runtime as unknown as { fields: Map<number, FieldControls> }).fields;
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
      const src = field.audio?.getAttribute("src") ?? null;
      return { state: field.state, repeat: field.repeat, pause: field.pause, label, src };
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
