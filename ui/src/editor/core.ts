// editor-core.js: loaded once per editor webview from /_addons/<package>/web/ (SPEC §5.3).
//
// Python's bootstrap calls window.__snappy.mount(data) for every note (or queues data in
// window.__snappyQ until this script has loaded). Mounting is synchronous: the toolbar is
// cloned from one pre-parsed <template>, and one delegated listener per document handles
// every control. Python answers edits through window.__snappy.receive(event).
import type {
  BridgeEvent,
  EditOp,
  FieldEvent,
  HistoryDirection,
  HistoryEvent,
  MountData,
  MountField,
  PlaySettings,
  SourceEvent,
  StatusEvent,
  StatusKind,
} from "../shared/contracts";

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
};
const MAX_REPEAT_PAUSE = 10;

// The undo and redo split buttons (F-TB-19): label, tooltip, and the reason shown while disabled.
const HISTORY: Readonly<Record<HistoryDirection, readonly [string, string, string]>> = {
  undo: ["Undo", "Undo the last action and restore the previous file", "Nothing to undo yet"],
  redo: ["Redo", "Redo the last undone action and restore the next file", "Nothing to redo yet"],
};

// Label and tooltip of each edit, in toolbar order (the original's texts).
const EDITS: ReadonlyArray<readonly [EditOp, string, string]> = [
  ["slower", "Slower", "Create a new file with slower audio"],
  ["faster", "Faster", "Create a new file with faster audio"],
  ["volume-down", "Volume -", "Create a new file with quieter audio"],
  ["volume-up", "Volume +", "Create a new file with louder audio"],
];
const EDIT_OPS = new Set<string>(EDITS.map(([op]) => op));

type PlayState = "stopped" | "playing" | "paused";
type MenuKind = HistoryDirection | "play";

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

function createTemplate(): HTMLTemplateElement {
  const template = document.createElement("template");
  template.innerHTML =
    '<div class="sae-controls" role="toolbar">' +
    '<span class="sae-split" data-sae-split="play">' +
    `<button type="button" class="sae-button sae-split-main" data-sae-command="play" title="${TEXT.playTitle}">${TEXT.play}</button>` +
    `<button type="button" class="sae-button sae-split-toggle" data-sae-menu="play" aria-haspopup="menu" aria-expanded="false" aria-label="${TEXT.playMenu}" title="${TEXT.playMenu}.">▾</button>` +
    "</span>" +
    EDITS.map(
      ([op, label, title]) => `<button type="button" class="sae-button" data-sae-command="${op}" title="${title}">${label}</button>`,
    ).join("") +
    (["undo", "redo"] as const)
      .map(
        (direction) =>
          `<span class="sae-split" data-sae-split="${direction}">` +
          `<button type="button" class="sae-button sae-split-main" data-sae-command="${direction}" disabled title="${HISTORY[direction][2]}">${HISTORY[direction][0]}</button>` +
          `<button type="button" class="sae-button sae-split-toggle" data-sae-menu="${direction}" aria-haspopup="menu" aria-expanded="false" aria-label="${HISTORY[direction][0]} history" title="${HISTORY[direction][0]} history">▾</button>` +
          "</span>",
      )
      .join("") +
    '<span class="sae-status" role="status" aria-live="polite"></span>' +
    "</div>";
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
  ".sae-split{position:relative;display:inline-flex}" +
  ".sae-split-main{border-top-right-radius:0;border-bottom-right-radius:0}" +
  ".sae-split-toggle{border-left:0;border-top-left-radius:0;border-bottom-left-radius:0;padding:2px 4px}" +
  ".sae-menu{position:absolute;top:100%;left:0;z-index:20;display:flex;flex-direction:column;min-width:180px;" +
  "max-height:320px;overflow:auto;margin-top:2px;padding:4px;border:1px solid var(--border,#999);border-radius:4px;" +
  "background:var(--canvas-elevated,var(--canvas,#fff));box-shadow:0 2px 8px rgba(0,0,0,.25)}" +
  ".sae-menu-item{font:inherit;font-size:12px;text-align:left;padding:4px 8px;border:0;border-radius:3px;" +
  "background:transparent;color:var(--fg,inherit);cursor:pointer}" +
  ".sae-menu-item:hover,.sae-menu-item:focus-visible{background:var(--button-hover-bg,rgba(128,128,128,.2))}" +
  '.sae-menu-item[aria-checked="true"]::before{content:"✓ "}.sae-menu-item[aria-checked="false"]::before{content:"   "}' +
  ".sae-menu-field{font-size:12px;padding:4px 8px;white-space:nowrap}.sae-menu-field input{width:4em;margin:0 4px}";

class Runtime {
  private template = createTemplate();
  private note = "";
  private play: PlaySettings = { repeat: true, pause: 0 };
  private test = false;
  private fields = new Map<number, FieldControls>();
  private waiting: MountField[] = [];
  private observer: MutationObserver | null = null;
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
    const style = document.createElement("style");
    style.textContent = STYLE;
    document.head.appendChild(style);
  }

  mount(data: MountData): void {
    const started = performance.now();
    this.dispose();
    this.note = data.note;
    this.play = data.play ?? { repeat: true, pause: 0 };
    this.early.clear();
    if (data.test && !this.test) {
      this.test = true;
      win.__snappyTest = createTestApi(this);
    }
    const timing: MountTiming = { note: data.note, mountMs: 0, mountedAt: null };
    this.timings.push(timing);
    if (this.timings.length > 1000) this.timings.shift();
    this.waiting = data.fields.slice();
    this.mountReady(timing);
    if (this.waiting.length) {
      this.observer = new MutationObserver(() => this.mountReady(timing));
      this.observer.observe(document.body, { childList: true, subtree: true });
    }
    timing.mountMs = performance.now() - started;
  }

  receive(event: BridgeEvent): void {
    if (event.note !== this.note) return;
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

  private mountReady(timing: MountTiming): void {
    const started = performance.now();
    const still: MountField[] = [];
    for (const field of this.waiting) {
      const container = document.querySelector(`.field-container[data-index="${field.ord}"]`);
      if (!container) {
        still.push(field);
        continue;
      }
      const root = (this.template.content.firstElementChild as HTMLElement).cloneNode(true) as HTMLElement;
      root.dataset.saeOrd = String(field.ord);
      root.dataset.saeSource = field.filename;
      container.after(root);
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
      };
      this.fields.set(field.ord, controls);
      if (this.busy) this.setLocked(controls, true);
      const early = this.early.get(field.ord);
      if (early) this.applyHistory(controls, early);
    }
    this.waiting = still;
    if (!still.length && this.observer) {
      this.observer.disconnect();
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
      if (field.audio) {
        field.audio.removeAttribute("src"); // frees the media player now, not at the next collection
        field.audio.load?.();
      }
      field.root.remove();
    }
    this.fields.clear();
    document.querySelectorAll(".sae-controls").forEach((node) => node.remove());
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
      target?.closest<HTMLButtonElement>("[data-sae-command],[data-sae-menu],[data-sae-history],[data-sae-repeat]") ?? null;
    const menuDirection = button?.dataset.saeMenu;
    const inMenu = !!this.menu && !!target && (this.menu.node.contains(target) || target === this.toggleOf(this.menu));
    if (this.menu && !inMenu) this.closeMenu(false);
    if (!button) return;
    const field = this.fieldFor(button);
    if (!field || button.disabled || this.busy) return;
    event.preventDefault();
    if (menuDirection === "undo" || menuDirection === "redo" || menuDirection === "play") {
      if (this.menu) {
        this.closeMenu(false);
      } else {
        this.openMenu(field, menuDirection);
      }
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
    } else if (command && EDIT_OPS.has(command)) {
      this.lock(field);
      this.setStatus(field, "processing", TEXT.processing);
      win.pycmd?.("snappy:" + JSON.stringify({ cmd: "edit", note: this.note, ord: field.ord, op: command }));
    }
  }

  private sendHistory(field: FieldControls, direction: HistoryDirection, steps: number): void {
    this.lock(field);
    win.pycmd?.("snappy:" + JSON.stringify({ cmd: "history", note: this.note, ord: field.ord, direction, steps }));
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
    if (this.menu?.field === field && this.menu.kind !== "play") this.fillMenu(this.menu);
  }

  private toggleOf(menu: OpenMenu): HTMLButtonElement | null {
    return menu.field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${menu.kind}"]`);
  }

  private openMenu(field: FieldControls, kind: MenuKind): void {
    const toggle = field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${kind}"]`);
    if (!toggle) return;
    const node = document.createElement("div");
    node.className = "sae-menu";
    node.setAttribute("role", "menu");
    node.setAttribute("aria-label", kind === "play" ? TEXT.playMenu : `${HISTORY[kind][0]} history`);
    toggle.after(node);
    toggle.setAttribute("aria-expanded", "true");
    this.menu = { field, kind, node };
    this.fillMenu(this.menu);
    node.querySelector<HTMLElement>("[role^=menuitem]")?.focus();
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

  private onChange(event: Event): void {
    const input = event.target instanceof HTMLInputElement && event.target.dataset.saeRepeatPause !== undefined ? event.target : null;
    const field = input ? this.fieldFor(input) : null;
    if (!input || !field) return;
    const value = Number(input.value);
    field.pause = Number.isFinite(value) ? Math.round(Math.min(MAX_REPEAT_PAUSE, Math.max(0, value)) * 10) / 10 : 0;
    input.value = String(field.pause);
  }

  private setPlayState(field: FieldControls, state: PlayState): void {
    field.state = state;
    const button = field.root.querySelector<HTMLButtonElement>('[data-sae-command="play"]');
    if (button) button.textContent = state === "playing" ? TEXT.pause : TEXT.play;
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
    } else {
      this.setStatus(field, "error", TEXT.unavailable);
    }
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
