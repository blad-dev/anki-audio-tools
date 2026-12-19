// editor-core.js: loaded once per editor webview from /_addons/<package>/web/ (SPEC §5.3).
//
// Python's bootstrap calls window.__snappy.mount(data) for every note (or queues data in
// window.__snappyQ until this script has loaded). Mounting is synchronous: the toolbar is
// cloned from one pre-parsed <template>, and one delegated listener per document handles
// every control. Python answers edits through window.__snappy.receive(event).
import type { BridgeEvent, EditOp, FieldEvent, MountData, MountField, StatusEvent, StatusKind } from "../shared/contracts";

const loadStarted = performance.now();
let loadMs = 0;

const TEXT = {
  play: "Play",
  playTitle: "Play or pause the current audio",
  processing: "Processing...",
};

// Label and tooltip of each edit, in toolbar order (the original's texts).
const EDITS: ReadonlyArray<readonly [EditOp, string, string]> = [
  ["slower", "Slower", "Create a new file with slower audio"],
  ["faster", "Faster", "Create a new file with faster audio"],
  ["volume-down", "Volume -", "Create a new file with quieter audio"],
  ["volume-up", "Volume +", "Create a new file with louder audio"],
];
const EDIT_OPS = new Set<string>(EDITS.map(([op]) => op));

interface FieldControls {
  ord: number;
  filename: string;
  root: HTMLElement;
  status: HTMLElement;
  audio: HTMLAudioElement | null;
  busy: boolean;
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
    `<button type="button" class="sae-button" data-sae-command="play" title="${TEXT.playTitle}">${TEXT.play}</button>` +
    EDITS.map(
      ([op, label, title]) => `<button type="button" class="sae-button" data-sae-command="${op}" title="${title}">${label}</button>`,
    ).join("") +
    '<span class="sae-status" role="status" aria-live="polite"></span>' +
    "</div>";
  return template;
}

const STYLE =
  ".sae-controls{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:2px 0 6px}" +
  ".sae-button{font:inherit;font-size:12px;padding:2px 8px;border-radius:4px;cursor:pointer;" +
  "border:1px solid var(--border,#999);background:var(--button-bg,transparent);color:var(--fg,inherit)}" +
  ".sae-button:disabled{opacity:.5;cursor:default}" +
  ".sae-status{font-size:12px;color:var(--fg-subtle,#666)}" +
  '.sae-status[data-kind="error"]{color:var(--accent-danger,#c00)}';

class Runtime {
  private template = createTemplate();
  private note = "";
  private test = false;
  private fields = new Map<number, FieldControls>();
  private waiting: MountField[] = [];
  private observer: MutationObserver | null = null;
  readonly timings: MountTiming[] = [];

  constructor() {
    document.addEventListener("click", (event) => this.onClick(event), true);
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
    if (!field) return;
    if (event.type === "field") {
      this.applyField(field, event);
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
      this.fields.set(field.ord, {
        ord: field.ord,
        filename: field.filename,
        root,
        status: root.querySelector(".sae-status") as HTMLElement,
        audio: null,
        busy: false,
      });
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
    this.observer?.disconnect();
    this.observer = null;
    for (const field of this.fields.values()) {
      field.audio?.pause();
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

  private prepare(field: FieldControls): HTMLAudioElement {
    const url = mediaUrl(field.filename);
    if (!field.audio) {
      field.audio = document.createElement("audio");
      field.audio.preload = "auto";
      field.audio.hidden = true;
      field.root.appendChild(field.audio);
    }
    if (field.audio.getAttribute("src") !== url) {
      field.audio.setAttribute("src", url);
      field.audio.load?.();
    }
    return field.audio;
  }

  private onClick(event: Event): void {
    const button = event.target instanceof Element ? event.target.closest<HTMLButtonElement>("[data-sae-command]") : null;
    if (!button) return;
    const field = this.fieldFor(button);
    if (!field || button.disabled || field.busy) return;
    event.preventDefault();
    const command = button.dataset.saeCommand;
    if (command === "play") {
      const audio = this.prepare(field);
      if (audio.paused) {
        void audio.play().catch(() => undefined);
      } else {
        audio.pause();
      }
    } else if (command && EDIT_OPS.has(command)) {
      field.audio?.pause();
      this.setBusy(field, true);
      this.setStatus(field, "processing", TEXT.processing);
      win.pycmd?.("snappy:" + JSON.stringify({ cmd: "edit", note: this.note, ord: field.ord, op: command }));
    }
  }

  private setBusy(field: FieldControls, busy: boolean): void {
    field.busy = busy;
    field.root.querySelectorAll<HTMLButtonElement>("button").forEach((node) => {
      node.disabled = busy;
    });
  }

  private setStatus(field: FieldControls, kind: StatusKind, text: string, title = ""): void {
    field.status.dataset.kind = kind;
    field.status.textContent = text;
    field.status.title = title;
  }

  private applyStatus(field: FieldControls, event: StatusEvent): void {
    this.setStatus(field, event.kind, event.code ? `${event.code}: ${event.text}` : event.text, event.title);
    if (event.kind !== "processing") this.setBusy(field, false);
  }

  private applyField(field: FieldControls, event: FieldEvent): void {
    field.filename = event.filename;
    field.root.dataset.saeSource = event.filename;
    if (field.audio) this.prepare(field);
    this.setStatus(field, "info", event.text ?? "");
    this.setBusy(field, false);
  }
}

interface TestApi {
  loadMs: number;
  timings: MountTiming[];
  playing(ord: number): boolean;
  audio(ord: number): HTMLAudioElement | null;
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
  };
}

const runtime = new Runtime();
win.__snappy = runtime;
const queued = win.__snappyQ ?? [];
win.__snappyQ = [];
const last = queued[queued.length - 1];
if (last) runtime.mount(last);
loadMs = performance.now() - loadStarted;
