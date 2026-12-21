// The inline graph (F-GRA-01, F-GRA-03, F-GRA-08), part of editor-lazy.js: pitch and intensity on a Canvas
// (SPEC §5.3), the cursor and its flag as HTML over it, and the graph area's own controls. The runtime in
// editor-core.js keeps each field's analysis (FieldControls.track); this draws it.
import type {
  GraphEvent,
  GraphRecordingCondition,
  GraphSmoothness,
  GraphVoiceLock,
  GraphVoiceRange,
  QuickKey,
} from "../shared/contracts";
import { GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE } from "../shared/contracts";
import { icon } from "./icons";
import { clampToRange } from "./region";
import type { FieldControls, GraphState, MenuHost } from "./shared";
import {
  KEY_PAN,
  WHEEL_PAN,
  ZOOM_FACTOR,
  canPan,
  fullViewport,
  isFull,
  maxSpanMs,
  normalizeViewport,
  panViewport,
  playbackFollow,
  sameViewport,
  spanOf,
  visibleSlice,
  wheelZoomFactor,
  zoomAround,
  zoomToRange,
  zoomViewport,
  type Viewport,
} from "./viewport";

// The original's SVG geometry (viewBox 620×150, scaled down below 620 px): the plot runs from y 28 to its
// baseline at 116, 10 px in from each side; time labels sit at y 142.
const WIDTH = 620;
const HEIGHT = 150;
const SIDE = 10;
const TOP = 28;
const BASE = 116;
const FLAG_WIDTH = 82;
const FLAG_HEIGHT = 20;

export const GRAPH_TEXT = {
  aria: "Audio graph",
  imageAria: "Audio pitch and intensity visualization",
  play: "Play",
  description:
    "To draw an accurate graph, we need to know some details about the speaker and surroundings.",
  connect: "Connect holes in graph",
  connectNote:
    "Bridges tiny missing gaps when the pitch line disappears for a moment.",
  draw: "Draw",
  zoomGroup: "Graph zoom",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  zoomSelection: "Zoom to selection",
  zoomFit: "Fit whole clip",
  noSelection: "Select part of the graph before zooming to a selection.",
};

// The zoom buttons' icons, as the original drew them (Lucide); here, not in icons.ts, so they stay out of the core bundle.
const CIRCLE = '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>';
const ZOOM_ICONS = {
  in: `${CIRCLE}<path d="M11 8v6"/><path d="M8 11h6"/>`,
  out: `${CIRCLE}<path d="M8 11h6"/>`,
  selection:
    '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/>' +
    '<path d="M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3"/><path d="m16 16-1.9-1.9"/>',
  fit: '<path d="M15 3h6v6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/><path d="M9 21H3v-6"/>',
} as const;

function zoomIcon(name: keyof typeof ZOOM_ICONS): string {
  return (
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ZOOM_ICONS[name]}</svg>`
  );
}

type Option<T extends string> = readonly [T, string, string]; // value, label, tooltip

export interface GraphChoice {
  key: Extract<
    QuickKey,
    | "graph_voice_range"
    | "graph_recording_condition"
    | "graph_voice_lock"
    | "graph_smoothness"
  >;
  slug: string;
  title: string;
  note: string;
  options: ReadonlyArray<Option<string>>;
}

const VOICES: ReadonlyArray<Option<GraphVoiceRange>> = [
  [
    "bass",
    "Bass voice",
    "Lowest adult voices.\nExample: deep male narration or a bass singer.",
  ],
  ["low", "Low voice", "Lower voices.\nExample: most adult male speech."],
  [
    "general",
    "Normal voice",
    "Middle-range voices.\nExample: mixed speakers or any clip where you are not sure yet.",
  ],
  ["high", "High voice", "Higher voices.\nExample: many adult female voices."],
  [
    "child",
    "Child/falcetto",
    "Highest voices.\nExample: children, teens, or strong falsetto.",
  ],
];
const CONDITIONS: ReadonlyArray<Option<GraphRecordingCondition>> = [
  ["auto", "Auto", "Lets the analyzer guess the best setting for this clip."],
  [
    "very_noisy",
    "Very noisy",
    "For heavy background noise.\nExample: street traffic, train noise, cafe chatter, or strong fan hiss.",
  ],
  [
    "noisy",
    "Noisy",
    "For noticeable noise.\nExample: classroom recordings, office hum, or distant chatter.",
  ],
  [
    "normal",
    "Normal",
    "For everyday recordings.\nExample: phone speech in a mostly quiet room.",
  ],
  [
    "clean",
    "Clean",
    "For clean close-mic audio.\nExample: headset speech or a quiet study room.",
  ],
  [
    "studio",
    "Studio",
    "For very clean recordings.\nExample: treated room audio or a studio microphone.",
  ],
];
const LOCKS: ReadonlyArray<Option<GraphVoiceLock>> = [
  [
    "loose",
    "Loose",
    "Follows quick jumps more easily.\nUse this when you want more detail, even if the line looks jumpy.",
  ],
  [
    "balanced",
    "Balanced",
    "Keeps natural changes but filters some sudden jumps.\nGood default for most speech.",
  ],
  [
    "stable",
    "Stable",
    "Ignores more sudden jumps and keeps the line steadier.\nUse this when the graph keeps hopping between harmonics.",
  ],
];
const SMOOTHNESS: ReadonlyArray<Option<GraphSmoothness>> = [
  [
    "raw",
    "Raw",
    "Least smoothed graph.\nShows the most detail, but the pitch line can have many sharp angles.",
  ],
  [
    "balanced",
    "Balanced",
    "Good default for most speech.\nKeeps visible detail while reducing small jagged changes.",
  ],
  [
    "smooth",
    "Smooth",
    "Cleaner graph for reading overall intonation.\nHides more tiny bends and angles.",
  ],
  [
    "very_smooth",
    "Very smooth",
    "Smoothest graph.\nBest when you only need the broad pitch movement, not every small corner.",
  ],
];

// The Graph popover's groups, in the original's order (F-GRA-11).
export const GRAPH_CHOICES: readonly GraphChoice[] = [
  {
    key: "graph_voice_range",
    slug: "voice-range",
    title: "Speaker's voice",
    note: "Who is speaking on the recording? How low or high is the voice you hear?",
    options: VOICES,
  },
  {
    key: "graph_recording_condition",
    slug: "recording-condition",
    title: "Recording condition",
    note: "How noisy or echoey is the recording around the speaker?",
    options: CONDITIONS,
  },
  {
    key: "graph_voice_lock",
    slug: "voice-lock",
    title: "Voice lock",
    note: "How much should the pitch line ignore quick jumps and stay on the same voice?",
    options: LOCKS,
  },
  {
    key: "graph_smoothness",
    slug: "smoothness",
    title: "Smoothness",
    note: "",
    options: SMOOTHNESS,
  },
];
export const DROPOUTS: {
  key: "graph_connect_short_dropouts_ms";
  min: number;
  max: number;
  step: number;
} = {
  key: "graph_connect_short_dropouts_ms",
  min: GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE[0],
  max: GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE[1],
  step: 30,
};

export function clampDropouts(raw: number): number {
  return Math.min(DROPOUTS.max, Math.max(DROPOUTS.min, Math.round(raw)));
}

export const GRAPH_STYLE =
  ".sae-graph{flex:1 0 100%;display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-areas:'actions graph zoom' '. scroll .' '. settings .';" +
  "gap:4px 8px;align-items:center;color:var(--fg,inherit)}" +
  ".sae-graph-actions{grid-area:actions}.sae-graph-plot{grid-area:graph;position:relative;min-width:0}" +
  ".sae-graph-plot>canvas{display:block;width:100%}" +
  ".sae-graph-plot:focus-visible{outline:2px solid #2563eb;outline-offset:1px}" +
  ".sae-graph-zoom{grid-area:zoom;align-self:start;display:flex;flex-direction:column;gap:4px}.sae-graph-zoom[hidden]{display:flex;visibility:hidden}" +
  ".sae-graph-zoom button{width:26px;height:26px;display:grid;place-items:center;padding:0;border:1px solid currentColor;border-radius:6px;" +
  "background:transparent;color:inherit;opacity:.8;cursor:pointer}.sae-graph-zoom button:hover:not(:disabled){opacity:1}" +
  ".sae-graph-zoom button:disabled,.sae-graph-zoom button[aria-disabled=true]{opacity:.35;cursor:not-allowed}" +
  ".sae-time-scrollbar{grid-area:scroll;min-width:0}.sae-time-scrollbar[hidden]{display:none}" +
  ".sae-time-scrollbar-scroll{height:14px;max-width:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:thin}" +
  ".sae-time-scrollbar-spacer{height:1px}" +
  ".sae-graph-play{width:58px;height:58px;display:grid;place-items:center;border:0;border-radius:12px;background:#2563eb;color:#fff;cursor:pointer}" +
  ".sae-graph-play:disabled{opacity:.45;cursor:not-allowed}.sae-graph-play>svg{width:28px;height:28px}" +
  ".sae-graph-cursor{position:absolute;left:0;top:0;width:1.5px;background:#7a1600;pointer-events:none;will-change:transform}" +
  "html.night-mode .sae-graph-cursor,body.nightMode .sae-graph-cursor,[data-bs-theme=dark] .sae-graph-cursor{background:#ff8a80}" +
  `.sae-graph-flag{position:absolute;left:0;top:0;width:${FLAG_WIDTH}px;height:${FLAG_HEIGHT}px;box-sizing:border-box;font-size:11px;` +
  "line-height:18px;text-align:center;white-space:nowrap;border:1px solid currentColor;border-radius:4px;pointer-events:none;" +
  "background:var(--canvas,#fff)}" +
  ".sae-graph-settings{grid-area:settings;display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px}" +
  ".sae-graph-settings input{width:4.5em;margin:0 4px}.sae-graph-settings select{margin-left:4px}";

export function formatTime(ms: number, durationMs: number): string {
  return durationMs < 2000
    ? `${Math.round(ms)} ms`
    : `${(ms / 1000).toFixed(2)}s`;
}

// Start, middle and end of the view (the whole clip unless zoomed); a label equal to the one before it is left out.
export function axisLabels(durationMs: number, startMs = 0, endMs = durationMs): string[] {
  return axisTicks(durationMs, startMs, endMs).map(([, label]) => label);
}

/** The pitch axis: the clip's highest and lowest Hz, which the pitch line spans (F-GRA-01); none without pitch. */
export function pitchAxisLabels(minHz: number | null, maxHz: number | null): string[] {
  return minHz === null || maxHz === null ? [] : [`${Math.round(maxHz)} Hz`, `${Math.round(minHz)} Hz`];
}

function axisTicks(durationMs: number, startMs: number, endMs: number): Array<readonly [number, string]> {
  const ticks: Array<readonly [number, string]> = [];
  for (const ms of [startMs, (startMs + endMs) / 2, endMs]) {
    const label = formatTime(ms, durationMs);
    if (ticks[ticks.length - 1]?.[1] !== label) ticks.push([ms, label]);
  }
  return ticks;
}

// The pitch at ``ms``: between two voiced frames it is interpolated; beside an unvoiced one, or outside the
// frames, there is none.
export function pitchAt(
  track: Pick<GraphEvent, "times_ms" | "pitch_hz">,
  ms: number,
): number | null {
  const times = track.times_ms;
  if (!times.length || ms < times[0] || ms > times[times.length - 1])
    return null;
  let low = 0;
  let high = times.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (times[middle] <= ms) low = middle;
    else high = middle;
  }
  const before = track.pitch_hz[low];
  if (times[low] === ms) return before;
  const after = track.pitch_hz[high];
  if (before === null || after === null) return null;
  const span = times[high] - times[low];
  return span > 0
    ? before + ((after - before) * (ms - times[low])) / span
    : before;
}

export interface GraphModel {
  paths: Array<Array<readonly [number, number]>>; // [ms, hz] runs of voiced frames, two or more each
  pitchPoints: number;
  intensityPoints: number;
}

/**
 * The loudest frame of each device-pixel column ([x, value], x in device pixels), the intensity area's outline.
 * Filling all ~3000 frames of a 60 s clip cost 34 ms to raster without a GPU (P5); at one point per column
 * the area looks the same.
 */
export function columnPeaks(
  xs: readonly number[],
  values: readonly (number | null)[],
): [number, number][] {
  const peaks: [number, number][] = [];
  let column = Number.NaN;
  xs.forEach((x, index) => {
    const raw = values[index];
    const value = typeof raw === "number" && Number.isFinite(raw) ? raw : 0;
    const here = Math.floor(x);
    const last = peaks[peaks.length - 1];
    if (here !== column || !last) {
      column = here;
      peaks.push([x, value]);
    } else if (value > last[1]) {
      last[0] = x;
      last[1] = value;
    }
  });
  return peaks;
}

export function graphModel(track: GraphEvent): GraphModel {
  const paths: GraphModel["paths"] = [];
  let run: Array<readonly [number, number]> = [];
  const close = () => {
    if (run.length >= 2) paths.push(run);
    run = [];
  };
  track.times_ms.forEach((ms, index) => {
    const hz = track.pitch_hz[index];
    if (hz === null) close();
    else run.push([ms, hz]);
  });
  close();
  return {
    paths,
    pitchPoints: paths.reduce((sum, path) => sum + path.length, 0),
    intensityPoints: track.intensity.length,
  };
}

// One field's graph area: the Play rail, the plot and the settings bar, before the field's status line.
export class FieldGraph {
  readonly node: HTMLElement;
  private readonly plot: HTMLElement;
  private readonly canvas: HTMLCanvasElement;
  private readonly cursor: HTMLElement;
  private readonly flag: HTMLElement;
  private track: GraphEvent | null = null;
  private model: GraphModel | null = null;
  private live = false; // the audio plays or is paused: the line is its position
  private cursorMs = 0; // the line: where the audio is while it plays or is paused, else the anchor
  private anchorMs = 0; // where the user placed the cursor
  private gesture: (() => void) | null = null;
  // What the last paint used: the plot's CSS width, the logical width (≥ 620) and the scale between them.
  private width = 0;
  private logical = WIDTH;
  private scale = 1;
  private color = "";
  private redrawnAt = 0;
  private paintedAt = 0;
  private drawMs = 0;
  private cursorFrameMs = 0;
  // F-GRA-04: the part of the clip the plot shows, and the zoom frame's cost; the wheel's events of one frame wait
  // here to be one paint.
  private view: Viewport = fullViewport(0);
  private selection: { startMs: number; endMs: number } | null = null;
  private zoomFrameMs = 0;
  private paints = 0;
  private wheel: { factor: number; ratio: number; pan: number; frame: number } | null = null;
  private readonly zoom: HTMLElement;
  private readonly zoomSelection: HTMLButtonElement;
  private readonly scrollbar: HTMLElement;
  private readonly scroller: HTMLElement;
  private readonly spacer: HTMLElement;
  private scrollerTimer = 0;
  private spacerPercent = 100;
  private syncedLeft = 0;

  constructor(
    private readonly field: FieldControls,
    private readonly host: MenuHost,
  ) {
    const ord = field.ord;
    const node = (this.node = document.createElement("div"));
    node.className = "sae-graph";
    node.setAttribute("role", "group");
    node.setAttribute("aria-label", GRAPH_TEXT.aria);
    node.dataset.testid = `sae-graph-${ord}`;
    const actions = document.createElement("div");
    actions.className = "sae-graph-actions";
    actions.dataset.testid = `sae-graph-action-rail-${ord}`;
    // Play is the toolbar's Play in the graph area (F-GRA-03): the runtime's click handler plays and pauses it.
    if (field.root.querySelector('[data-sae-command="play"]')) {
      const play = document.createElement("button");
      play.type = "button";
      play.className = "sae-graph-play";
      play.dataset.saeCommand = "play";
      play.dataset.testid = `sae-graph-play-${ord}`;
      play.setAttribute(
        "aria-label",
        field.state === "playing" ? "Pause" : GRAPH_TEXT.play,
      );
      play.innerHTML = icon(field.state === "playing" ? "pause" : "play");
      play.disabled = field.root.dataset.busy === "true";
      actions.append(play);
    }
    const plot = (this.plot = document.createElement("div"));
    plot.className = "sae-graph-plot";
    plot.dataset.testid = `sae-graph-plot-${ord}`;
    const canvas = (this.canvas = document.createElement("canvas"));
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", GRAPH_TEXT.imageAria);
    canvas.style.height = `${HEIGHT}px`; // at full width; without it the first drawing changes the layout again
    this.cursor = document.createElement("div");
    this.cursor.className = "sae-graph-cursor";
    this.flag = document.createElement("div");
    this.flag.className = "sae-graph-flag";
    plot.append(canvas, this.cursor, this.flag);
    plot.tabIndex = 0; // the zoom keys
    plot.addEventListener("pointerdown", (event) => this.onPointerDown(event));
    plot.addEventListener("wheel", (event) => this.onWheel(event), { passive: false });
    plot.addEventListener("keydown", (event) => this.onKey(event));
    const zoom = (this.zoom = this.zoomButtons());
    this.zoomSelection = zoom.querySelector<HTMLButtonElement>('[data-zoom="selection"]') as HTMLButtonElement;
    const scrollbar = (this.scrollbar = document.createElement("div"));
    scrollbar.className = "sae-time-scrollbar";
    scrollbar.dataset.testid = `sae-time-scrollbar-${ord}`;
    scrollbar.hidden = true;
    const scroller = (this.scroller = document.createElement("div"));
    scroller.className = "sae-time-scrollbar-scroll";
    scroller.dataset.testid = `sae-time-scrollbar-scroll-${ord}`;
    scroller.addEventListener("scroll", () => this.onScroll());
    this.spacer = document.createElement("div");
    this.spacer.className = "sae-time-scrollbar-spacer";
    scroller.append(this.spacer);
    scrollbar.append(scroller);
    node.append(actions, plot, zoom, scrollbar, this.settings(host));
    field.status.before(node);
    this.setSelection(null);
  }

  // The zoom buttons (F-GRA-04), beside the plot; out of sight until there is a graph, but taking their place already.
  private zoomButtons(): HTMLElement {
    const ord = this.field.ord;
    const group = document.createElement("div");
    group.className = "sae-graph-zoom";
    group.setAttribute("role", "toolbar");
    group.setAttribute("aria-label", GRAPH_TEXT.zoomGroup);
    group.dataset.testid = `sae-zoom-controls-${ord}`;
    group.hidden = true;
    const buttons: Array<[keyof typeof ZOOM_ICONS, string]> = [
      ["in", GRAPH_TEXT.zoomIn],
      ["out", GRAPH_TEXT.zoomOut],
      ["selection", GRAPH_TEXT.zoomSelection],
      ["fit", GRAPH_TEXT.zoomFit],
    ];
    for (const [name, label] of buttons) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.zoom = name;
      button.dataset.testid = `sae-zoom-${name}-${ord}`;
      button.title = button.ariaLabel = label;
      button.innerHTML = zoomIcon(name);
      group.append(button);
    }
    // A press keeps the focus where it was (the editor's field), as the original's.
    group.addEventListener("mousedown", (event) => event.preventDefault());
    group.addEventListener("click", (event) => {
      const name = (event.target as Element).closest<HTMLElement>("[data-zoom]")?.dataset.zoom;
      if (name === "in") this.zoomBy(ZOOM_FACTOR);
      else if (name === "out") this.zoomBy(1 / ZOOM_FACTOR);
      else if (name === "selection") this.zoomToSelection();
      else if (name === "fit") this.fit();
    });
    return group;
  }

  /** The selection Zoom to selection fits (F-GRA-06 sets it); none disables the button, with its reason. */
  setSelection(range: { startMs: number; endMs: number } | null): void {
    this.selection = range;
    const button = this.zoomSelection;
    button.setAttribute("aria-disabled", String(range === null));
    button.title = button.ariaLabel = range ? GRAPH_TEXT.zoomSelection : `${GRAPH_TEXT.zoomSelection}\n${GRAPH_TEXT.noSelection}`;
  }

  // The settings bar (F-GRA-03): Speaker's voice and Connect holes, the field's own values.
  private settings(host: MenuHost): HTMLElement {
    const ord = this.field.ord;
    const bar = document.createElement("div");
    bar.className = "sae-graph-settings";
    const voice = document.createElement("label");
    voice.append(GRAPH_CHOICES[0].title);
    const select = document.createElement("select");
    select.dataset.saeGraphKey = "graph_voice_range";
    select.dataset.testid = `sae-graph-voice-range-${ord}`;
    for (const [value, label, tooltip] of VOICES) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      option.title = tooltip;
      select.append(option);
    }
    select.value = host.quickValue(ord, "graph_voice_range");
    voice.append(select);
    const holes = document.createElement("label");
    holes.title = GRAPH_TEXT.connectNote;
    holes.append(GRAPH_TEXT.connect);
    const input = document.createElement("input");
    Object.assign(input, {
      type: "number",
      min: String(DROPOUTS.min),
      max: String(DROPOUTS.max),
      step: String(DROPOUTS.step),
    });
    input.value = String(host.quickValue(ord, DROPOUTS.key));
    input.dataset.saeGraphKey = DROPOUTS.key;
    input.dataset.testid = `sae-graph-connect-dropouts-${ord}`;
    holes.append(input, "ms");
    bar.append(voice, holes);
    return bar;
  }

  /** The field's values again, after new defaults (F-SPL-06). */
  syncSettings(host: MenuHost): void {
    this.node
      .querySelectorAll<HTMLInputElement | HTMLSelectElement>(
        "[data-sae-graph-key]",
      )
      .forEach((control) => {
        if (control === document.activeElement) return;
        control.value = String(
          host.quickValue(
            this.field.ord,
            control.dataset.saeGraphKey as QuickKey,
          ),
        );
      });
  }

  /** No graph while a new one is analyzed; the layout is done now, not when the analysis arrives (P5). */
  clear(): void {
    this.track = this.model = null;
    this.cursorMs = this.anchorMs = 0;
    this.resetView(0);
    this.canvas
      .getContext("2d")
      ?.clearRect(0, 0, this.canvas.width, this.canvas.height);
    this.cursor.hidden = this.flag.hidden = true;
    this.width = this.plot.clientWidth;
    this.color = getComputedStyle(this.node).color;
  }

  /** A new analysis: drawn with the cursor back at the start (F-GRA-08). */
  show(track: GraphEvent): void {
    this.track = track;
    this.model = graphModel(track);
    this.cursorMs = this.anchorMs = Math.min(track.duration_ms, this.host.mark(this.field).cursorMs);
    this.resetView(track.duration_ms);
    this.cursor.hidden = this.flag.hidden = false;
    this.width = -1;
    this.draw();
    // P5's end: the first frame showing it, as the harness measures first frames (the frame, then a task).
    requestAnimationFrame(() =>
      setTimeout(() => {
        if (this.track === track) this.paintedAt = performance.now();
      }, 0),
    );
  }

  /** Paints again when the plot's width changed since the last paint (a resize), from the kept series. */
  draw(force = false): void {
    const track = this.track;
    const model = this.model;
    if (!track || !model) return;
    const width = this.plot.clientWidth;
    if (!force && width === this.width) return;
    const started = performance.now();
    this.width = width;
    this.logical = Math.max(WIDTH, width);
    this.scale = width > 0 ? width / this.logical : 1;
    this.color ||= getComputedStyle(this.node).color;
    const height = HEIGHT * this.scale;
    const ratio = window.devicePixelRatio || 1;
    // Resizing the canvas reallocates it; a zoom frame, which keeps the size, only paints over it.
    const cssHeight = `${height}px`;
    if (this.canvas.style.height !== cssHeight) this.canvas.style.height = cssHeight;
    const pixelsWide = Math.round(width * ratio);
    const pixelsHigh = Math.round(height * ratio);
    if (this.canvas.width !== pixelsWide) this.canvas.width = pixelsWide;
    if (this.canvas.height !== pixelsHigh) this.canvas.height = pixelsHigh;
    const context = this.canvas.getContext("2d");
    if (context && width > 0) this.paint(context, track, model, ratio);
    this.placeCursor();
    this.paints++;
    this.redrawnAt = performance.now();
    this.drawMs = this.redrawnAt - started;
  }

  private x(ms: number): number {
    const view = this.view;
    return SIDE + ((ms - view.startMs) / Math.max(1, view.endMs - view.startMs)) * (this.logical - 2 * SIDE);
  }

  private paint(
    context: CanvasRenderingContext2D,
    track: GraphEvent,
    model: GraphModel,
    ratio: number,
  ): void {
    const scale = this.scale * ratio;
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.clearRect(0, 0, this.logical, HEIGHT);
    context.fillStyle = context.strokeStyle = this.color;
    // Zoomed in, the series stop at the plot's edges; only the frames in view are drawn (F-GRA-04).
    const view = this.view;
    const zoomed = !isFull(view);
    if (zoomed) {
      context.save();
      context.beginPath();
      context.rect(SIDE, 0, this.logical - 2 * SIDE, HEIGHT);
      context.clip();
    }
    // Intensity: an area up from the baseline (0..1 of the plot's height).
    const times = track.times_ms;
    const [first, last] = visibleSlice(times, view.startMs, view.endMs);
    if (last > first) {
      context.globalAlpha = 0.12;
      context.beginPath();
      context.moveTo(this.x(times[first]), BASE);
      const columns = new Array<number>(last - first);
      for (let index = first; index < last; index++) columns[index - first] = this.x(times[index]) * scale;
      const peaks = columnPeaks(columns, track.intensity.slice(first, last));
      for (const [x, value] of peaks)
        context.lineTo(x / scale, BASE - value * (BASE - TOP));
      context.lineTo(this.x(times[last - 1]), BASE);
      context.closePath();
      context.fill();
    }
    // Pitch: each voiced run as one line, Hz linear between the clip's own bounds.
    const low = track.pitch_min_hz ?? 0;
    const range = (track.pitch_max_hz ?? low) - low;
    const y = (hz: number) =>
      range > 0 ? BASE - ((hz - low) / range) * (BASE - TOP) : (BASE + TOP) / 2;
    // The original's drop shadow (1 px down, 18 % black) as a stroke of its own: a blurred canvas shadow
    // costs a long clip tens of ms to raster without a GPU (P5).
    const line = new Path2D();
    for (const path of model.paths) {
      if (path[path.length - 1][0] < view.startMs || path[0][0] > view.endMs) continue;
      let from = 0;
      while (from < path.length - 1 && path[from + 1][0] < view.startMs) from++;
      let to = from;
      while (to < path.length - 1 && path[to][0] <= view.endMs) to++;
      for (let index = from; index <= to; index++) {
        const [ms, hz] = path[index];
        if (index === from) line.moveTo(this.x(ms), y(hz));
        else line.lineTo(this.x(ms), y(hz));
      }
    }
    context.lineWidth = 3;
    context.lineCap = context.lineJoin = "round";
    context.globalAlpha = 0.18;
    context.strokeStyle = "#000";
    context.translate(0, 1 / this.scale);
    context.stroke(line);
    context.translate(0, -1 / this.scale);
    context.globalAlpha = 0.9;
    context.strokeStyle = this.color;
    context.stroke(line);
    if (zoomed) context.restore();
    // The time axis: three ticks with their labels.
    context.globalAlpha = 0.8;
    context.strokeStyle = this.color;
    context.lineWidth = 1;
    context.font = "11px sans-serif";
    const ticks = axisTicks(track.duration_ms, view.startMs, view.endMs);
    ticks.forEach(([ms, label], index) => {
      const x = this.x(ms);
      context.beginPath();
      context.moveTo(x, BASE);
      context.lineTo(x, BASE + 4);
      context.stroke();
      context.textAlign =
        index === 0
          ? "left"
          : index === ticks.length - 1 && ms > 0
            ? "right"
            : "center";
      context.fillText(label, x, 142);
    });
    // The pitch axis: the highest and lowest Hz at the left edge, which is the same at every zoom. They start right of
    // the line a cursor at the clip's start makes, so that line does not strike through them.
    const hz = pitchAxisLabels(track.pitch_min_hz ?? null, track.pitch_max_hz ?? null);
    if (hz.length) {
      context.textAlign = "left";
      context.fillText(hz[0], SIDE + 4, TOP + 9);
      context.fillText(hz[1], SIDE + 4, BASE - 3);
    }
    context.globalAlpha = 1;
  }

  /** The cursor placed at ``ms``, as a click does: the line and the anchor it returns to after playback. */
  setCursor(ms: number): void {
    const duration = this.track?.duration_ms ?? 0;
    const started = performance.now();
    this.cursorMs = this.anchorMs = Math.round(Math.min(duration, Math.max(0, ms)));
    this.placeCursor();
    this.host.placed(this.field, this.anchorMs, false);
    this.cursorFrameMs = performance.now() - started;
  }

  /** The cursor line at ``ms`` while the audio plays (the view follows it), and back at the anchor on ``null``. */
  progress(ms: number | null): void {
    if (!this.track) return;
    this.live = ms !== null;
    this.cursorMs = ms ?? this.anchorMs;
    const view = ms === null ? null : playbackFollow(this.view, ms);
    if (view) this.setView(view);
    else this.placeCursor();
  }

  /** The time ``clientX`` is at on the plot, as it shows now. */
  private msAt(clientX: number): number {
    const { left, width } = this.plotBox();
    const ratio = width > 0 ? Math.max(0, Math.min(1, (clientX - left) / width)) : 0;
    return this.view.startMs + ratio * spanOf(this.view);
  }

  /** A click or drag moves the cursor; playing audio pauses for it and goes on from where it ends (F-GRA-05). */
  private onPointerDown(event: PointerEvent): void {
    if (!this.track || event.button !== 0 || this.gesture) return;
    event.preventDefault();
    this.plot.focus({ preventScroll: true });
    const resume = this.host.suspend(this.field);
    const at = (moved: PointerEvent): number => Math.round(clampToRange(this.msAt(moved.clientX), this.selection));
    const move = (moved: PointerEvent): void => {
      this.cursorMs = at(moved);
      this.placeCursor();
    };
    const end = (released: PointerEvent): void => {
      this.endGesture();
      const ms = at(released);
      this.cursorMs = this.anchorMs = ms;
      this.placeCursor();
      this.host.placed(this.field, ms, resume);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    this.gesture = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
    move(event);
  }

  private endGesture(): void {
    this.gesture?.();
    this.gesture = null;
  }

  /** The cursor where a click at ``clientX`` puts it. */
  setCursorAtClientX(
    clientX: number,
  ): { cursorMs: number; cursorX: number } | null {
    if (!this.track) return null;
    this.setCursor(this.msAt(clientX));
    const rect = this.cursor.getBoundingClientRect();
    return { cursorMs: this.cursorMs, cursorX: rect.left + rect.width / 2 };
  }

  private plotBox(): { left: number; width: number } {
    const rect = this.canvas.getBoundingClientRect();
    return {
      left: rect.left + SIDE * this.scale,
      width: (this.logical - 2 * SIDE) * this.scale,
    };
  }

  private flagText(): string {
    const track = this.track;
    if (!track) return "";
    const hz = pitchAt(track, this.cursorMs);
    return `${formatTime(this.cursorMs, track.duration_ms)} / ${hz === null ? "--" : Math.round(hz)} Hz`;
  }

  private placeCursor(): void {
    // A cursor outside the zoomed view is hidden, with its flag; it stays where it is for when the view returns.
    const inView = this.track !== null && this.cursorMs >= this.view.startMs && this.cursorMs <= this.view.endMs;
    if (this.cursor.hidden === inView) this.cursor.hidden = this.flag.hidden = !inView;
    if (!inView) return;
    const scale = this.scale;
    const x = this.x(this.cursorMs) * scale;
    const style = this.cursor.style;
    style.top = `${TOP * scale}px`;
    style.height = `${(BASE - TOP) * scale}px`;
    style.transform = `translate3d(${x - 0.75}px,0,0)`;
    const text = this.flagText();
    if (this.flag.textContent !== text) this.flag.textContent = text;
    const right = Math.max(
      SIDE * scale,
      this.width - SIDE * scale - FLAG_WIDTH,
    );
    const left = Math.min(right, Math.max(SIDE * scale, x - FLAG_WIDTH / 2));
    this.flag.style.transform = `translate3d(${left}px,${Math.max(0, TOP * scale - FLAG_HEIGHT - 4)}px,0)`;
  }

  // --- F-GRA-04: zoom and pan ---------------------------------------------------------------------------

  private limits(): { maxSpanMs: number } {
    return { maxSpanMs: maxSpanMs(this.width > 0 ? (this.logical - 2 * SIDE) * this.scale : 0) };
  }

  /** The graph is gone: its waiting wheel events and scroller update have nothing left to draw. */
  dispose(): void {
    this.endGesture();
    this.dropPending();
    this.track = this.model = null;
  }

  private dropPending(): void {
    if (this.wheel) cancelAnimationFrame(this.wheel.frame);
    this.wheel = null;
    clearTimeout(this.scrollerTimer);
    this.scrollerTimer = 0;
  }

  /** The whole clip again, for a new or cleared analysis; waiting wheel events and scroller updates are dropped. */
  private resetView(durationMs: number): void {
    this.dropPending();
    this.view = fullViewport(durationMs);
    this.zoom.hidden = durationMs <= 0;
    this.scrollbar.hidden = true;
    this.spacerPercent = 100;
  }

  /** Shows ``next``: one paint, the cursor, and the scroller after it. ``fromScroller``: the scroller moved it already. */
  private setView(next: Viewport, fromScroller = false): void {
    if (!this.track || sameViewport(next, this.view)) return;
    const started = performance.now();
    this.view = next;
    this.draw(true);
    if (!fromScroller) this.syncScroller();
    this.zoomFrameMs = performance.now() - started;
  }

  /** The view ``startMs``..``endMs``, kept inside the clip and at least 250 ms wide. */
  setViewport(startMs: number, endMs: number): void {
    if (this.track) this.setView(normalizeViewport(startMs, endMs, this.track.duration_ms));
  }

  private zoomBy(factor: number): void {
    this.setView(zoomViewport(this.view, this.cursorMs, factor, this.limits()));
  }

  fit(): void {
    if (this.track) this.setView(fullViewport(this.track.duration_ms));
  }

  /** The view that fits ``startMs``..``endMs`` with 10 % of padding. */
  zoomToRange(startMs: number, endMs: number): void {
    if (this.track) this.setView(zoomToRange(startMs, endMs, this.track.duration_ms, this.limits()));
  }

  private zoomToSelection(): void {
    if (this.selection) this.zoomToRange(this.selection.startMs, this.selection.endMs);
  }

  // Ctrl, Cmd or Alt and the wheel zoom around the pointer; Shift and the wheel, or a mostly horizontal one, pan a
  // zoomed view; a plain vertical wheel scrolls the page. A frame's events are one paint (nothing is drawn twice).
  private onWheel(event: WheelEvent): void {
    if (!this.track) return;
    const zoom = event.ctrlKey || event.metaKey || event.altKey;
    const across = Number(event.deltaX) || 0;
    const down = Number(event.deltaY) || 0;
    let pan = 0;
    if (!zoom) {
      if (!canPan(this.view) || !(event.shiftKey || Math.abs(across) > Math.abs(down))) return;
      pan = event.shiftKey ? across || down : across;
      if (!pan) return;
    }
    event.preventDefault();
    const pending = (this.wheel ??= {
      factor: 1,
      ratio: 0.5,
      pan: 0,
      frame: requestAnimationFrame(() => this.flushWheel()),
    });
    if (zoom) {
      const { left, width } = this.plotBox();
      pending.ratio = width > 0 ? Math.max(0, Math.min(1, (event.clientX - left) / width)) : 0.5;
      pending.factor *= wheelZoomFactor(event.deltaY);
    } else {
      pending.pan += pan;
    }
  }

  private flushWheel(): void {
    const pending = this.wheel;
    this.wheel = null;
    if (!pending || !this.track) return;
    let next = this.view;
    if (pending.factor !== 1) next = zoomAround(next, pending.ratio, pending.factor, this.limits());
    if (pending.pan) next = panViewport(next, pending.pan * spanOf(next) * WHEEL_PAN);
    this.setView(next);
  }

  private onKey(event: KeyboardEvent): void {
    if (event.defaultPrevented || !this.track) return;
    const key = event.key;
    if (key === "+" || key === "=") this.zoomBy(ZOOM_FACTOR);
    else if (key === "-" || key === "_") this.zoomBy(1 / ZOOM_FACTOR);
    else if (key === "0") this.fit();
    else if ((key === "ArrowLeft" || key === "ArrowRight") && canPan(this.view))
      this.setView(panViewport(this.view, (key === "ArrowLeft" ? -1 : 1) * spanOf(this.view) * KEY_PAN));
    else return;
    event.preventDefault();
  }

  // The scroller under the plot is as wide as the clip is long, in views: its position is the view's start. It is
  // brought up to date in a task of its own, after the frame that zoomed (its layout is not the plot's business).
  private syncScroller(): void {
    if (this.scrollerTimer) return;
    this.scrollerTimer = window.setTimeout(() => {
      this.scrollerTimer = 0;
      const view = this.view;
      const hidden = !canPan(view);
      if (this.scrollbar.hidden !== hidden) this.scrollbar.hidden = hidden;
      if (hidden) return;
      this.spacerPercent = Math.max(100, (view.durationMs / spanOf(view)) * 100);
      this.spacer.style.width = `${this.spacerPercent}%`;
      const maxStart = view.durationMs - spanOf(view);
      this.scroller.scrollLeft = maxStart > 0 ? (view.startMs / maxStart) * this.scrollRange() : 0;
      this.syncedLeft = this.scroller.scrollLeft;
    }, 0);
  }

  private scrollRange(): number {
    const scroller = this.scroller;
    const client = scroller.clientWidth || scroller.getBoundingClientRect().width || 1;
    const measured = scroller.scrollWidth - client;
    return measured > 0 ? measured : Math.max(0, client * (this.spacerPercent / 100) - client);
  }

  private onScroll(): void {
    const view = this.view;
    if (!this.track || !canPan(view) || Math.abs(this.scroller.scrollLeft - this.syncedLeft) <= 1) return;
    const range = this.scrollRange();
    if (range <= 0) return;
    const maxStart = view.durationMs - spanOf(view);
    this.syncedLeft = this.scroller.scrollLeft; // this position is applied; a repeated event is not news
    const left = Math.max(0, Math.min(range, this.scroller.scrollLeft));
    const start = range - left <= 2 ? maxStart : Math.max(0, Math.min(maxStart, (left / range) * maxStart));
    this.setView(panViewport(view, start - view.startMs), true);
  }

  state(): GraphState {
    const track = this.track;
    const model = this.model;
    const box = this.plotBox();
    return {
      hidden: this.node.hidden !== false || !this.node.isConnected,
      hasTrack: track !== null,
      durationMs: track?.duration_ms ?? 0,
      sourceFilename: track?.filename ?? null,
      decoder: track?.decoder ?? null,
      pitchPaths: model?.paths.length ?? 0,
      pitchPoints: model?.pitchPoints ?? 0,
      intensityPoints: model?.intensityPoints ?? 0,
      cursorVisible: track !== null && !this.cursor.hidden,
      cursorMs: this.cursorMs,
      anchorMs: this.anchorMs,
      cursorX: this.cursor.hidden ? 0 : this.cursor.getBoundingClientRect().left + 0.75,
      progressMs: this.live ? this.cursorMs : this.anchorMs,
      flag: this.flagText(),
      viewportStartMs: this.view.startMs,
      viewportEndMs: this.view.endMs,
      xAxisLabels: track ? axisLabels(track.duration_ms, this.view.startMs, this.view.endMs) : [],
      yAxisLabels: track ? pitchAxisLabels(track.pitch_min_hz ?? null, track.pitch_max_hz ?? null) : [],
      colors: {
        cursor: getComputedStyle(this.cursor).backgroundColor,
        pitch: this.color,
        intensity: this.color,
      },
      plot: { left: box.left, width: box.width, redrawnAt: this.redrawnAt },
      frames: {
        paintedAt: this.paintedAt,
        drawMs: this.drawMs,
        cursorMs: this.cursorFrameMs,
        zoomMs: this.zoomFrameMs,
        paints: this.paints,
      },
    };
  }
}
