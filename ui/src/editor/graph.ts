// The inline graph (F-GRA-01, F-GRA-03, F-GRA-08), part of editor-lazy.js: pitch and intensity on a Canvas
// (SPEC §5.3), the cursor and its flag as HTML over it, and the graph area's own controls. The runtime in
// editor-core.js keeps each field's analysis (FieldControls.track); this draws it.
import type { Commands } from "./commands";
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
import { clampedStart, distanceTo } from "./align";
import { clampToRange, expandRange, isClick, normalizeRange, type Range, resizeRange, stepStart } from "./region";
import type { FieldControls, GraphState, MenuHost } from "./shared";
import { boxOf, sizeNow } from "./size";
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
import { Markers, defaultMarkers } from "./markers";
import { SelectionToolbar } from "./selection-toolbar";
import { t } from "../shared/t";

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
  aria: t`Audio graph`,
  imageAria: t`Audio pitch and intensity visualization`,
  play: t`Play`,
  description:
    t`To draw an accurate graph, we need to know some details about the speaker and surroundings.`,
  connect: t`Connect holes in graph`,
  connectNote:
    t`Bridges tiny missing gaps when the pitch line disappears for a moment.`,
  draw: t`Draw`,
  drawTitle: t`Draw a pitch/intensity graph`,
  zoomGroup: t`Graph zoom`,
  zoomIn: t`Zoom in`,
  zoomOut: t`Zoom out`,
  zoomSelection: t`Zoom to selection`,
  zoomFit: t`Fit whole clip`,
  resizeStart: t`Resize selection start`,
  resizeEnd: t`Resize selection end`,
  repeating: (seconds: number) => t`Repeating in ${seconds}s`,
  noSelection: t`Select part of the graph before zooming to a selection.`,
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
    '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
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
    t`Bass voice`,
    t`Lowest adult voices.\nExample: deep male narration or a bass singer.`,
  ],
  ["low", t`Low voice`, t`Lower voices.\nExample: most adult male speech.`],
  [
    "general",
    t`Normal voice`,
    t`Middle-range voices.\nExample: mixed speakers or any clip where you are not sure yet.`,
  ],
  ["high", t`High voice`, t`Higher voices.\nExample: many adult female voices.`],
  [
    "child",
    t`Child/falcetto`,
    t`Highest voices.\nExample: children, teens, or strong falsetto.`,
  ],
];
const CONDITIONS: ReadonlyArray<Option<GraphRecordingCondition>> = [
  ["auto", t`Auto`, t`Lets the analyzer guess the best setting for this clip.`],
  [
    "very_noisy",
    t`Very noisy`,
    t`For heavy background noise.\nExample: street traffic, train noise, cafe chatter, or strong fan hiss.`,
  ],
  [
    "noisy",
    t`Noisy`,
    t`For noticeable noise.\nExample: classroom recordings, office hum, or distant chatter.`,
  ],
  [
    "normal",
    t`Normal¦recording`,
    t`For everyday recordings.\nExample: phone speech in a mostly quiet room.`,
  ],
  [
    "clean",
    t`Clean`,
    t`For clean close-mic audio.\nExample: headset speech or a quiet study room.`,
  ],
  [
    "studio",
    t`Studio`,
    t`For very clean recordings.\nExample: treated room audio or a studio microphone.`,
  ],
];
const LOCKS: ReadonlyArray<Option<GraphVoiceLock>> = [
  [
    "loose",
    t`Loose`,
    t`Follows quick jumps more easily.\nUse this when you want more detail, even if the line looks jumpy.`,
  ],
  [
    "balanced",
    t`Balanced`,
    t`Keeps natural changes but filters some sudden jumps.\nGood default for most speech.`,
  ],
  [
    "stable",
    t`Stable`,
    t`Ignores more sudden jumps and keeps the line steadier.\nUse this when the graph keeps hopping between harmonics.`,
  ],
];
const SMOOTHNESS: ReadonlyArray<Option<GraphSmoothness>> = [
  [
    "raw",
    t`Raw`,
    t`Least smoothed graph.\nShows the most detail, but the pitch line can have many sharp angles.`,
  ],
  [
    "balanced",
    t`Balanced`,
    t`Good default for most speech.\nKeeps visible detail while reducing small jagged changes.`,
  ],
  [
    "smooth",
    t`Smooth`,
    t`Cleaner graph for reading overall intonation.\nHides more tiny bends and angles.`,
  ],
  [
    "very_smooth",
    t`Very smooth`,
    t`Smoothest graph.\nBest when you only need the broad pitch movement, not every small corner.`,
  ],
];

// The Graph popover's groups, in the original's order (F-GRA-11).
export const GRAPH_CHOICES: readonly GraphChoice[] = [
  {
    key: "graph_voice_range",
    slug: "voice-range",
    title: t`Speaker's voice`,
    note: t`Who is speaking on the recording? How low or high is the voice you hear?`,
    options: VOICES,
  },
  {
    key: "graph_recording_condition",
    slug: "recording-condition",
    title: t`Recording condition`,
    note: t`How noisy or echoey is the recording around the speaker?`,
    options: CONDITIONS,
  },
  {
    key: "graph_voice_lock",
    slug: "voice-lock",
    title: t`Voice lock`,
    note: t`How much should the pitch line ignore quick jumps and stay on the same voice?`,
    options: LOCKS,
  },
  {
    key: "graph_smoothness",
    slug: "smoothness",
    title: t`Smoothness`,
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
  ".sae-graph{flex:1 0 100%;display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-areas:'actions graph zoom' '. scroll zoom' '. settings zoom';" +
  "gap:0 10px;align-items:start;color:var(--fg,inherit);--sae-accent:#1d4ed8;--sae-progress:#7a1600;--sae-voice:#0f766edb}" +
  ":is(html.night-mode,body.nightMode,[data-bs-theme=dark]) .sae-graph{--sae-accent:#8ab4ff;--sae-progress:#ff8a80;--sae-voice:#facc15f0}" +
  "@media (max-width:680px){.sae-graph{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:'actions zoom' 'graph graph' 'scroll scroll' 'settings settings'}" +
  ".sae-graph .sae-graph-zoom{flex-direction:row;justify-self:end}.sae-graph .sae-graph-actions{min-width:0;padding-bottom:0}.sae-graph .sae-graph-settings>label{flex:1 1 180px}}" +
  ".sae-graph-actions{grid-area:actions;align-self:stretch;display:grid;place-content:center;min-width:58px;padding-bottom:10px}.sae-graph-plot{grid-area:graph;position:relative;min-width:0}" +
  ".sae-graph-plot>canvas{display:block;width:100%}" +
  ".sae-graph-plot:focus{outline:none}.sae-graph-plot:focus-visible:not(.sae-clicked){outline:2px solid #2563eb;outline-offset:1px}" +
  ".sae-graph-zoom{grid-area:zoom;align-self:start;display:flex;flex-direction:column;gap:4px}.sae-graph-zoom[hidden]{display:flex;visibility:hidden}" +
  ".sae-graph .sae-graph-zoom button{width:26px;height:27px;display:grid;place-items:center;margin:0;padding:0;border:1px solid var(--sae-border);border-radius:7px;" +
  "background:transparent;color:inherit;cursor:pointer}" +
  ".sae-graph .sae-graph-zoom button:is(:disabled,[aria-disabled=true]){opacity:.45;cursor:not-allowed}" +
  ".sae-time-scrollbar{grid-area:scroll;min-width:0;margin-top:6px}.sae-time-scrollbar[hidden]{display:none}" +
  ".sae-time-scrollbar-scroll{height:14px;max-width:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:thin}" +
  ".sae-time-scrollbar-spacer{height:1px}" +
  // Under .sae-graph, so that Anki's own style of every button does not win.
  ".sae-graph .sae-on-voice{cursor:ew-resize}" +
  ".sae-graph .sae-graph-play{width:58px;height:58px;display:grid;place-items:center;border:1px solid #2563eb;border-radius:8px;background:transparent;color:#2563eb;cursor:pointer}" +
  ".sae-graph .sae-graph-play:is(:hover,:focus-visible):not(:disabled){background:#1d4ed8;border-color:#1d4ed8;color:#fff}" +
  ".sae-graph-play:disabled{opacity:.45;cursor:not-allowed}.sae-graph-play>svg{width:34px;height:34px}" +
  ".sae-graph-selection,.sae-graph-shade,.sae-selection-handle{position:absolute;left:0;box-sizing:border-box}.sae-graph-selection[hidden],.sae-graph-shade[hidden],.sae-graph .sae-selection-handle[hidden]{display:none}" +
  ".sae-graph-selection{border:1px solid;border-color:var(--sae-accent) currentColor;opacity:.65;pointer-events:none}.sae-graph-selection.draft{opacity:1;border-color:currentColor;border-style:dashed}" +
  // As dark as the original's two layers of 18 %, without the blur of the upper one.
  ".sae-graph-shade{background:rgb(0 0 0/33%);pointer-events:none}" +
  ".sae-graph .sae-selection-handle{display:flex;padding:0;flex-direction:column;align-items:center;justify-content:center;gap:9px;background:var(--button-bg,ButtonFace);color:var(--fg,ButtonText);" +
  "border:1px solid var(--border-subtle,var(--sae-border));border-radius:5px;cursor:col-resize;touch-action:none}.sae-selection-handle>span{display:block;width:6px;border-top:1px solid currentColor}" +
  ".sae-graph .sae-selection-handle:is(:hover,.dragging){box-shadow:0 0 5px currentColor}" +
  ".sae-graph-cursor{position:absolute;left:0;top:0;z-index:9;width:1.5px;opacity:.95;background:var(--sae-progress);pointer-events:none;will-change:transform}" +
  `.sae-graph-flag{position:absolute;left:0;top:0;z-index:9;width:${FLAG_WIDTH}px;height:${FLAG_HEIGHT}px;box-sizing:border-box;font-size:10px;font-weight:700;` +
  "line-height:18px;text-align:center;white-space:nowrap;border:1px solid var(--sae-progress);color:var(--sae-progress);border-radius:4px;pointer-events:none;" +
  "background:var(--canvas,Canvas)}.sae-graph-flag>span{font-weight:600;opacity:.62}" +
  // Two backgrounds: Chromium before 111 has no color-mix() and keeps the first.
  ".sae-graph-countdown{position:absolute;inset:0;z-index:3;display:grid;place-items:center;box-sizing:border-box;pointer-events:none;border:1px solid var(--sae-border);border-radius:8px;font-size:72px;font-weight:700;" +
  "line-height:1;background:rgb(128 128 128/25%);background:color-mix(in srgb,var(--canvas,Canvas) 84%,transparent)}" +
  ".sae-graph-settings{grid-area:settings;display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0;padding-top:10px}" +
  ".sae-graph-settings>label{display:inline-flex;align-items:center;gap:6px;box-sizing:border-box;min-height:32px;padding:3px 8px;border:1px solid var(--sae-border);border-radius:7px;" +
  "font-weight:700;white-space:nowrap;color:var(--sae-subtle,GrayText)}" +
  "@supports (color:color-mix(in srgb,red,blue)){.sae-graph-settings>label{border-color:color-mix(in srgb,var(--sae-border) 70%,transparent);" +
  "background:color-mix(in srgb,var(--canvas,Canvas) 92%,var(--sae-border))}}" +
  // Under .sae-graph for the same reason.
  ".sae-graph .sae-graph-settings :is(select,input){box-sizing:border-box;min-height:24px;margin:0;padding:0;border:0;background:transparent;color:var(--fg,CanvasText);font:inherit;font-size:13px;font-weight:400}" +
  ".sae-graph .sae-graph-settings select{min-width:8em;padding-right:18px}" +
  ".sae-graph .sae-graph-settings input{width:61px;padding:2px 5px;border:1px solid var(--sae-border);border-radius:5px;background:var(--canvas-elevated,Canvas);font-size:11px}.sae-graph-settings small{font-size:11px}";

export function formatTime(ms: number, durationMs: number): string {
  return durationMs < 2000
    ? `${Math.round(ms)} ms`
    : t`${(ms / 1000).toFixed(2)}s`;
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
  return before + ((after - before) * (ms - times[low])) / span;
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

/** The pitch line's pieces: a run of voiced frames each. */
export function pitchRuns(track: Pick<GraphEvent, "times_ms" | "pitch_hz">): GraphModel["paths"] {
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
  return paths;
}

export function graphModel(track: GraphEvent): GraphModel {
  const paths = pitchRuns(track);
  return {
    paths,
    pitchPoints: paths.reduce((sum, path) => sum + path.length, 0),
    intensityPoints: track.intensity.length,
  };
}

/** A recording over the graph (F-GRA-02): its place on the timeline, and its pitch once it is known. */
export interface Voice {
  startMs: number;
  endMs: number;
  runs: GraphModel["paths"];
  lowHz: number | null;
  highHz: number | null;
  /** The user drags it (SPEC C23): it starts at ``startMs`` now. */
  moved?: (startMs: number) => void;
}
const GRAB = 8; // px around the recording's line that take hold of it

/** Where a pitch goes on the plot: Hz linear between the lowest and the highest shown. */
function pitchScale([lowest, highest]: readonly [number | null, number | null]): (hz: number) => number {
  const low = lowest ?? 0;
  const range = (highest ?? low) - low;
  return (hz) => (range > 0 ? BASE - ((hz - low) / range) * (BASE - TOP) : (BASE + TOP) / 2);
}

// One field's graph area: the Play rail, the plot and the settings bar, before the field's status line.
export class FieldGraph {
  readonly node: HTMLElement;
  private readonly plot: HTMLElement;
  private readonly canvas: HTMLCanvasElement;
  private readonly cursor: HTMLElement;
  private readonly flag: HTMLElement;
  private voice?: HTMLSelectElement; // only with a Graph button in the toolbar
  private readonly flagPitch = document.createElement("span");
  private track: GraphEvent | null = null;
  private model: GraphModel | null = null;
  private recorded: Voice | null = null;
  private others: readonly Voice[] = []; // recordings before or after that one (SPEC C24)
  private levels: Array<readonly [number, number]> = []; // [ms, 0..1]: what the microphone hears, while it records
  private live = false; // the audio plays or is paused: the line is its position
  private cursorMs = 0; // the line: where the audio is while it plays or is paused, else the anchor
  private anchorMs = 0; // where the user placed the cursor
  private gesture: (() => void) | null = null;
  // What the last paint used: the plot's CSS width, the logical width (≥ 620) and the scale between them.
  private width = 0;
  private logical = WIDTH;
  private scale = 1;
  // The graph area is always 150 px high, as the original's; a narrow graph is drawn smaller, in the middle of it.
  private offset = 0;
  private toolbar: SelectionToolbar | null = null;
  private color = "";
  private ratio = 0; // the screen's, which moving the window to another one changes
  private counter: HTMLElement | null = null; // the seconds left over the plot
  private countTimer = 0;
  private redrawnAt = 0;
  private paintedAt = 0;
  private drawMs = 0;
  private cursorFrameMs = 0;
  private selectionFrameMs = 0;
  // F-GRA-04: the part of the clip the plot shows, and the zoom frame's cost; the wheel's events of one frame wait
  // here to be one paint.
  private view: Viewport = fullViewport(0);
  private draft: Range | null = null;
  private readonly band: HTMLElement;
  private readonly shades: HTMLElement[];
  private readonly handles: { start: HTMLElement; end: HTMLElement };
  private zoomFrameMs = 0;
  private paints = 0;
  private wheel: { factor: number; ratio: number; pan: number; frame: number } | null = null;
  private readonly markers: Markers | null = null;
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
    private readonly commands: Commands,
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
    const toolbarPlay = field.root.querySelector<HTMLButtonElement>('[data-sae-command="play"]');
    if (toolbarPlay) {
      const play = document.createElement("button");
      play.type = "button";
      play.className = "sae-graph-play";
      play.dataset.saeCommand = "play";
      play.dataset.testid = `sae-graph-play-${ord}`;
      play.setAttribute(
        "aria-label",
        field.state === "playing" ? t`Pause` : GRAPH_TEXT.play,
      );
      play.title = toolbarPlay.title;
      play.innerHTML = icon(field.state === "playing" ? "pause" : "play");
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
    this.flag.append("", this.flagPitch);
    this.band = this.overlay("sae-graph-selection", "selection");
    this.shades = [this.overlay("sae-graph-shade", "shade-before"), this.overlay("sae-graph-shade", "shade-after")];
    this.handles = { start: this.handle("start"), end: this.handle("end") };
    plot.append(canvas, ...this.shades, this.band, this.handles.start, this.handles.end, this.cursor, this.flag);
    plot.tabIndex = 0; // the zoom keys
    plot.setAttribute("role", "group");
    plot.setAttribute("aria-label", GRAPH_TEXT.imageAria);
    plot.addEventListener("pointerdown", (event) => this.onPointerDown(event));
    plot.addEventListener("pointermove", (event) => {
      if (this.recorded && !this.gesture) plot.classList.toggle("sae-on-voice", this.onVoice(event));
    });
    plot.addEventListener("blur", () => plot.classList.remove("sae-clicked"));
    plot.addEventListener("wheel", (event) => this.onWheel(event), { passive: false });
    plot.addEventListener("keydown", (event) => this.onKey(event));
    const zoom = (this.zoom = this.zoomButtons());
    if (host.markerStrip) {
      this.markers = new Markers(field, plot, host.markerIntervalMs, { strip: host.markerStrip, shift: host.markerShift }, () => host.mark(field), {
        msAt: (clientX) => this.msAt(clientX),
        changed: () => {
          this.placeSelection();
          this.syncSteps();
        },
        move: (range) => this.commit(range, range.startMs, host.suspend(field)),
      });
    }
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
    if (toolbarPlay) node.append(actions);
    node.append(plot, zoom, scrollbar);
    if (field.root.querySelector('[data-sae-command="graph"]')) node.append(this.settings(host));
    this.syncSelection();
  }

  /** Puts the area into the page, locked if the toolbar is: it may have locked since the area was built. */
  attach(): void {
    const play = this.node.querySelector<HTMLButtonElement>(".sae-graph-play");
    if (play) play.disabled = this.field.root.dataset.busy === "true";
    this.field.status.before(this.node);
  }

  private overlay(className: string, name: string, tag: "div" | "button" = "div"): HTMLElement {
    const node = document.createElement(tag);
    node.className = className;
    node.dataset.testid = `sae-graph-${name}-${this.field.ord}`;
    node.hidden = true;
    return node;
  }

  // A selection's edge handle (F-GRA-06): dragging it resizes the selection.
  private handle(edge: "start" | "end"): HTMLElement {
    const node = this.overlay("sae-selection-handle", `selection-resize-${edge}`, "button") as HTMLButtonElement;
    node.type = "button";
    node.setAttribute("aria-label", edge === "start" ? GRAPH_TEXT.resizeStart : GRAPH_TEXT.resizeEnd);
    node.dataset.testid = `sae-selection-resize-${edge}-${this.field.ord}`;
    node.dataset.edge = edge;
    node.innerHTML = "<span></span><span></span><span></span>";
    node.addEventListener("pointerdown", (event) => {
      if (event.button === 0) this.resizeGesture(event, edge);
    });
    return node;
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

  /** The selection the user made, as the field's mark keeps it: the whole clip until it is changed. */
  private get selection(): Range | null {
    return this.host.mark(this.field).selection ?? null;
  }

  // Zoom to selection fits a selection that is a part of the clip; without one the button says why it can't.
  private syncSelection(): void {
    const range = this.selection;
    const part = range !== null && this.track !== null && (range.startMs > 0 || range.endMs < this.track.duration_ms);
    const button = this.zoomSelection;
    button.setAttribute("aria-disabled", String(!part));
    button.title = button.ariaLabel = part ? GRAPH_TEXT.zoomSelection : `${GRAPH_TEXT.zoomSelection}\n\n${GRAPH_TEXT.noSelection}`;
    this.placeSelection();
    this.syncSteps();
  }

  // Where Back or Forward would move the selection; the whole clip is none unless they made it (F-CHO-02, F-CHO-03).
  private stepTo(direction: "previous" | "next"): Range | null {
    const track = this.track;
    if (!track || track.filename !== this.field.filename) return null;
    const { stepped } = this.host.mark(this.field);
    const markers = this.markersMs();
    const selection = this.selection;
    const whole = selection !== null && selection.startMs <= 0 && selection.endMs >= track.duration_ms;
    return stepStart(markers, whole && !stepped ? null : selection, direction, track.duration_ms);
  }

  syncSteps(): void {
    const { root } = this.field;
    for (const [name, direction] of [["back", "previous"], ["forward", "next"]] as const) {
      const button = root.querySelector<HTMLButtonElement>(`[data-sae-command="chorusing-${name}"]`);
      const disabled = root.dataset.busy === "true" || !this.stepTo(direction);
      if (button && button.disabled !== disabled) button.disabled = disabled;
    }
  }

  /** Back or Forward (F-CHO-03): playing audio starts again on the new selection; the cursor stays where it was placed. */
  step(direction: "previous" | "next"): void {
    const selection = this.stepTo(direction);
    if (!selection) return;
    this.host.moved(this.field, { selection, stepped: true }, this.host.suspend(this.field));
    this.syncSelection();
  }

  /** Auto-advance after the last pass: the selection goes back one marker (F-CHO-04). */
  // The clip's markers: without a strip nobody moved them.
  private markersMs(): readonly number[] {
    if (!this.track) return [];
    return this.host.mark(this.field).markers ?? defaultMarkers(this.track.duration_ms, this.host.markerIntervalMs);
  }

  advance(): boolean {
    const mark = this.host.mark(this.field);
    const range = this.track && mark.selection && stepStart(this.markersMs(), mark.selection, "previous", this.track.duration_ms);
    if (!range) return false;
    Object.assign(mark, { selection: range, stepped: true, fromStart: true });
    this.syncSelection();
    return true;
  }

  /** The band, the shade outside it and the two handles, for the draft of a gesture or else the selection. */
  private placeSelection(): void {
    const track = this.track;
    const range = this.draft ?? this.selection;
    const shown = track !== null && range !== null && this.view.endMs > this.view.startMs;
    const hide = (node: HTMLElement) => {
      if (!node.hidden) node.hidden = true;
    };
    if (!shown || !range) {
      [this.band, ...this.shades, this.handles.start, this.handles.end].forEach(hide);
      this.toolbar?.hide();
      if (track) this.placeMarkers(track, null);
      else this.markers?.hide();
      return;
    }
    const view = this.view;
    const scale = this.scale;
    const top = this.offset + TOP * scale;
    const height = (BASE - TOP) * scale;
    const left = SIDE * scale;
    const right = this.width - SIDE * scale;
    const clamp = (ms: number): number => Math.max(left, Math.min(right, this.x(ms) * scale));
    const start = clamp(range.startMs);
    const end = clamp(range.endMs);
    const whole = range.startMs <= 0 && range.endMs >= track.duration_ms;
    const outside = range.endMs < view.startMs || range.startMs > view.endMs;
    const place = (node: HTMLElement, x: number, width: number, show: boolean) => {
      if (node.hidden === show) node.hidden = !show;
      if (!show) return;
      const style = node.style;
      style.top = `${top}px`;
      style.height = `${height}px`;
      style.width = `${width}px`;
      style.transform = `translate3d(${x}px,0,0)`;
    };
    place(this.band, start, Math.max(0, end - start), !outside);
    this.band.classList.toggle("draft", this.draft !== null);
    place(this.shades[0], left, start - left, !outside && !whole && start > left);
    place(this.shades[1], end, right - end, !outside && (!whole || this.totalMs > track.duration_ms) && end < right);
    const edges = [
      [this.handles.start, range.startMs, start],
      [this.handles.end, range.endMs, end],
    ] as const;
    for (const [node, ms, x] of edges) {
      const visible = this.selection !== null && ms >= view.startMs && ms <= view.endMs;
      place(node, x - 5, 10, visible);
      if (visible) node.style.top = `${top + height * 0.1}px`;
      if (visible) node.style.height = `${height * 0.8}px`;
      node.classList.toggle("dragging", this.draft !== null && this.selection !== null);
    }
    if (this.draft) this.toolbar?.hide();
    else this.toolbar?.place(end, top + height, HEIGHT, !whole);
    this.placeMarkers(track, this.draft ? null : range);
  }

  private placeMarkers(track: GraphEvent, selection: Range | null): void {
    if (!this.markers) return;
    const scale = this.scale;
    const place = {
      ...this.view,
      left: SIDE * scale,
      right: this.width - SIDE * scale,
      top: this.offset + TOP * scale,
      bottom: this.offset + BASE * scale,
      scale,
      x: (ms: number) => this.x(ms) * scale,
    };
    this.markers.place(place, track.duration_ms, selection);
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
    for (const [value, label] of VOICES) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.append(option);
    }
    select.value = host.quickValue(ord, "graph_voice_range");
    this.voice = select;
    this.nameVoice();
    voice.append(select);
    const holes = document.createElement("label");
    holes.title = `${GRAPH_TEXT.connect}\n${GRAPH_TEXT.connectNote}`;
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
    const unit = document.createElement("small");
    unit.textContent = "ms";
    holes.append(input, unit);
    bar.append(voice, holes);
    return bar;
  }

  // The voice's tooltip explains the one chosen.
  private nameVoice(): void {
    if (!this.voice) return;
    const [, label, about] = VOICES.find(([value]) => value === this.voice?.value) ?? VOICES[0];
    this.voice.title = `${label}\n${about}`;
  }

  /** The field's values again, after new defaults (F-SPL-06) or a change. */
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
    this.nameVoice();
  }

  /** The timeline: the clip, or as long as a recording that goes on after it. */
  private get totalMs(): number {
    return Math.max(this.track?.duration_ms ?? 0, this.recorded?.endMs ?? 0, ...this.others.map(({ endMs }) => endMs));
  }

  // The clip's and the recordings' pitch share the axis.
  private pitchBounds(): readonly [number | null, number | null] {
    const { track, recorded, others } = this;
    const known = (...values: Array<number | null | undefined>): number[] => values.filter((hz) => typeof hz === "number");
    const lows = known(track?.pitch_min_hz, recorded?.lowHz, ...others.map(({ lowHz }) => lowHz));
    const highs = known(track?.pitch_max_hz, recorded?.highHz, ...others.map(({ highHz }) => highHz));
    return lows.length && highs.length ? [Math.min(...lows), Math.max(...highs)] : [null, null];
  }

  /** The finished recording drawn over the clip, or none, and faintly the ``others``; the line is back at the placed cursor, and a timeline whose length changed is in view whole. */
  setVoice(voice: Voice | null, others: readonly Voice[] = []): void {
    if (!voice && !this.recorded && !this.others.length && !others.length) return;
    this.recorded = voice;
    this.others = others;
    this.levels = [];
    this.plot.classList.remove("sae-on-voice");
    this.live = false;
    this.cursorMs = this.anchorMs;
    if (this.view.durationMs !== this.totalMs) this.resetView(this.totalMs);
    this.draw(true);
  }

  /** The recording that began at ``startMs`` has come to ``ms``: the line is there, and after the clip's end the timeline grows with it. */
  recordTo(startMs: number, ms: number): void {
    if (!this.track) return;
    ms = Math.round(ms); // as the view's ends, or the line is outside it for a frame
    this.recorded = { startMs, endMs: ms, runs: [], lowHz: null, highHz: null };
    this.live = true;
    this.cursorMs = ms;
    const view = { ...this.view, durationMs: this.totalMs };
    const next = playbackFollow(view, ms) ?? view;
    if (sameViewport(next, this.view)) this.placeCursor();
    else this.setView(next);
  }

  /** What the settings bar has at its end: which recording is meant; null for nothing. */
  choice(node: HTMLElement | null): void {
    this.node.querySelector(".sae-attempts")?.remove();
    if (node) this.node.querySelector(".sae-graph-settings")?.append(node);
  }

  /** How loud the microphone is at ``ms`` of the timeline, 0 to 1. */
  heard(ms: number, level: number): void {
    this.levels.push([ms, level]);
    this.draw(true);
  }

  /** The recording starts at ``startMs`` on the timeline: ``done`` once it stays there. */
  private moveVoice(startMs: number, done: boolean): void {
    const { recorded, track } = this;
    if (!recorded || !track) return;
    const start = clampedStart(startMs, recorded.runs, track.duration_ms);
    if (start !== recorded.startMs) recorded.moved?.(start);
    const length = recorded.endMs - recorded.startMs;
    this.recorded = { ...recorded, startMs: start, endMs: start + length };
    if (done && this.view.durationMs !== this.totalMs) {
      if (isFull(this.view)) this.resetView(this.totalMs);
      else this.view = normalizeViewport(this.view.startMs, this.view.endMs, this.totalMs);
      this.syncScroller();
    }
    this.draw(true);
  }

  /** Whether the pointer is on the recording's line. */
  private onVoice(event: PointerEvent): boolean {
    const { recorded } = this;
    if (!recorded?.runs.length || event.target instanceof HTMLButtonElement) return false;
    const { left, top } = boxOf(this.canvas);
    const size = sizeNow();
    const y = pitchScale(this.pitchBounds());
    const [atX, atY] = [(event.clientX / size - left) / this.scale, (event.clientY / size - top - this.offset) / this.scale];
    return distanceTo(recorded.runs, ([ms, hz]) => [this.x(recorded.startMs + ms), y(hz)], atX, atY) <= GRAB / this.scale;
  }

  /** The recording's line is dragged along the timeline (SPEC C23); a click on it moves the cursor, as elsewhere. */
  private voiceGesture(first: PointerEvent): void {
    const startMs = this.recorded!.startMs;
    const perPixel = spanOf(this.view) / Math.max(1, this.plotBox().width);
    let moving = false;
    const at = (event: PointerEvent): number => startMs + (event.clientX - first.clientX) * perPixel;
    this.drag(
      {
        move: (event) => {
          moving ||= Math.abs(event.clientX - first.clientX) > 3;
          if (moving) this.moveVoice(at(event), false);
        },
        end: (event) => {
          if (moving) this.moveVoice(at(event), true);
          else this.setCursor(this.msAt(event.clientX));
        },
        cancel: () => this.moveVoice(startMs, true),
      },
      first,
    );
  }

  /** No graph while a new one is analyzed; the layout is done now, not when the analysis arrives (P5). */
  clear(): void {
    this.track = this.model = null;
    this.cursorMs = this.anchorMs = 0;
    this.draft = null;
    this.endGesture();
    this.resetView(0);
    this.canvas
      .getContext("2d")
      ?.clearRect(0, 0, this.canvas.width, this.canvas.height);
    this.cursor.hidden = this.flag.hidden = true;
    this.width = this.plot.clientWidth;
  }

  /** A new analysis: drawn with the cursor back at the start (F-GRA-08). */
  show(track: GraphEvent): void {
    this.track = track;
    this.model = graphModel(track);
    const mark = this.host.mark(this.field);
    if (mark.selection === undefined) mark.selection = { startMs: 0, endMs: track.duration_ms };
    // Drawn on the picture of the file before, which stays until this one is here.
    if (mark.selection && mark.selection.endMs > track.duration_ms) mark.selection = normalizeRange(mark.selection.startMs, mark.selection.endMs, track.duration_ms);
    this.markers?.show(track.filename, track.duration_ms);
    this.cursorMs = this.anchorMs = Math.min(track.duration_ms, mark.cursorMs);
    this.draft = null;
    this.resetView(this.totalMs);
    this.cursor.hidden = this.flag.hidden = false;
    this.width = -1;
    this.draw();
    this.syncSelection();
    // P5's end: the first frame showing it, as the harness measures first frames (the frame, then a task).
    requestAnimationFrame(() =>
      setTimeout(() => {
        if (this.track !== track) return;
        this.paintedAt = performance.now();
        // The selection toolbar comes after the graph, which the user waits for (P5).
        this.toolbar ??= new SelectionToolbar(this.field, this.host, this.plot);
        this.placeSelection();
      }, 0),
    );
  }

  /** Paints again when the plot's width changed since the last paint (a resize), from the kept series. */
  draw(force = false): void {
    const track = this.track;
    const model = this.model;
    if (!track || !model) return;
    const width = this.plot.clientWidth;
    const ratio = (window.devicePixelRatio || 1) * sizeNow();
    if (!force && width === this.width && ratio === this.ratio) return;
    const started = performance.now();
    this.width = width;
    this.logical = Math.max(WIDTH, width);
    this.scale = width > 0 ? width / this.logical : 1;
    this.color = getComputedStyle(this.node).color; // each time: the theme may have changed
    this.ratio = ratio;
    this.offset = (HEIGHT * (1 - this.scale)) / 2;
    // Resizing the canvas reallocates it; a zoom frame, which keeps the size, only paints over it.
    const pixelsWide = Math.round(width * ratio);
    const pixelsHigh = Math.round(HEIGHT * ratio);
    if (this.canvas.width !== pixelsWide) this.canvas.width = pixelsWide;
    if (this.canvas.height !== pixelsHigh) this.canvas.height = pixelsHigh;
    const context = this.canvas.getContext("2d");
    if (context && width > 0) this.paint(context, track, model, ratio);
    this.placeCursor();
    this.placeSelection();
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
    context.setTransform(1, 0, 0, 1, 0, 0);
    context.clearRect(0, 0, this.canvas.width, this.canvas.height);
    context.setTransform(scale, 0, 0, scale, 0, this.offset * ratio);
    context.fillStyle = context.strokeStyle = this.color;
    // Zoomed in, the series stop at the plot's edges; only the frames in view are drawn (F-GRA-04).
    const view = this.view;
    const zoomed = !isFull(view) || [this.recorded, ...this.others].some((voice) => voice && voice.startMs < 0);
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
    // Pitch: each voiced run as one line.
    const y = pitchScale(this.pitchBounds());
    // The original's drop shadow (1 px down, 18 % black) as a stroke of its own: a blurred canvas shadow
    // costs a long clip tens of ms to raster without a GPU (P5).
    const line = this.pitchLine(model.paths, 0, y);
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
    const { recorded, levels } = this;
    if (levels.length) {
      context.fillStyle = getComputedStyle(this.node).getPropertyValue("--sae-voice");
      context.globalAlpha = 0.45;
      context.beginPath();
      context.moveTo(this.x(levels[0][0]), BASE);
      for (const [ms, level] of levels) context.lineTo(this.x(ms), BASE - level * (BASE - TOP));
      context.lineTo(this.x(levels[levels.length - 1][0]), BASE);
      context.closePath();
      context.fill();
      context.fillStyle = this.color;
    }
    if (this.others.length) {
      context.globalAlpha = 0.35;
      context.lineWidth = 1.5;
      context.strokeStyle = getComputedStyle(this.node).getPropertyValue("--sae-voice");
      for (const voice of this.others) context.stroke(this.pitchLine(voice.runs, voice.startMs, y));
    }
    if (recorded?.runs.length) {
      context.globalAlpha = 1; // the colour has its own
      context.lineWidth = 2.5;
      context.strokeStyle = getComputedStyle(this.node).getPropertyValue("--sae-voice");
      context.stroke(this.pitchLine(recorded.runs, recorded.startMs, y));
    }
    if (zoomed) context.restore();
    // The time axis: three ticks with their labels.
    context.globalAlpha = 0.8;
    context.strokeStyle = this.color;
    context.lineWidth = 1;
    context.font = "11px sans-serif";
    const ticks = axisTicks(this.totalMs, view.startMs, view.endMs);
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
    const hz = pitchAxisLabels(...this.pitchBounds());
    if (hz.length) {
      context.textAlign = "left";
      context.fillText(hz[0], SIDE + 4, TOP + 9);
      context.fillText(hz[1], SIDE + 4, BASE - 3);
    }
    context.globalAlpha = 1;
  }

  // The runs in view as one path, ``startMs`` after the timeline's start.
  private pitchLine(runs: GraphModel["paths"], startMs: number, y: (hz: number) => number): Path2D {
    const line = new Path2D();
    const first = this.view.startMs - startMs;
    const last = this.view.endMs - startMs;
    for (const path of runs) {
      if (path[path.length - 1][0] < first || path[0][0] > last) continue;
      let from = 0;
      while (from < path.length - 1 && path[from + 1][0] < first) from++;
      let to = from;
      while (to < path.length - 1 && path[to][0] <= last) to++;
      for (let index = from; index <= to; index++) {
        const [ms, hz] = path[index];
        if (index === from) line.moveTo(this.x(startMs + ms), y(hz));
        else line.lineTo(this.x(startMs + ms), y(hz));
      }
    }
    return line;
  }

  /** The cursor placed at ``ms``, as a click does: the line and the anchor it returns to after playback. */
  setCursor(ms: number): void {
    const duration = this.track?.duration_ms ?? 0;
    const started = performance.now();
    this.cursorMs = this.anchorMs = Math.round(Math.min(duration, Math.max(0, ms)));
    this.placeCursor();
    this.host.moved(this.field, { cursorMs: this.anchorMs }, false);
    this.cursorFrameMs = performance.now() - started;
  }

  /** The cursor line at ``ms`` while the audio plays, and back at the anchor on ``null``; the view follows it. */
  progress(ms: number | null): void {
    if (!this.track) return;
    this.live = ms !== null;
    if (ms === null) this.anchorMs = Math.min(this.track.duration_ms, this.host.mark(this.field).cursorMs);
    this.cursorMs = ms ?? this.anchorMs;
    // Playback's end brings the view back to the placed cursor, unless that is in it.
    const shown = ms === null && this.cursorMs >= this.view.startMs && this.cursorMs <= this.view.endMs;
    const view = shown ? null : playbackFollow(this.view, this.cursorMs);
    if (view) this.setView(view);
    else this.placeCursor();
  }

  /** Counts ``seconds`` down over the plot until playback repeats, a second at a time; 0 takes the number away. */
  countdown(seconds: number): void {
    clearTimeout(this.countTimer);
    const left = Math.max(0, Math.ceil(seconds));
    this.count(left, GRAPH_TEXT.repeating(left));
    if (left > 0) this.countTimer = window.setTimeout(() => this.countdown(left - 1), 1000);
  }

  /** The number over the plot, with what it counts for screen readers; 0 takes it away. */
  count(left: number, label = ""): void {
    if (left <= 0) {
      this.counter?.remove();
      this.counter = null;
      return;
    }
    if (!this.counter) {
      this.counter = document.createElement("div");
      this.counter.className = "sae-graph-countdown";
      this.counter.dataset.testid = `sae-graph-countdown-${this.field.ord}`;
      this.counter.setAttribute("role", "timer");
      this.plot.append(this.counter);
    }
    this.counter.textContent = String(left);
    this.counter.setAttribute("aria-label", label);
  }

  /** Whether ``clientX`` is on the selected part of the plot. */
  inSelection(clientX: number): boolean {
    const { selection } = this;
    const ms = this.msAt(clientX);
    return this.track !== null && selection !== null && ms >= selection.startMs && ms <= selection.endMs;
  }

  /** The time in the clip ``clientX`` is at on the plot, as it shows now. */
  private msAt(clientX: number): number {
    const { left, width } = this.plotBox();
    const ratio = width > 0 ? Math.max(0, Math.min(1, (clientX - left) / width)) : 0;
    return Math.min(this.track?.duration_ms ?? 0, this.view.startMs + ratio * spanOf(this.view));
  }

  // One pointer gesture at a time, tracked on the window: a move, an end, and a cancel (Escape or the system's).
  private drag(
    handlers: { move(event: PointerEvent): void; end(event: PointerEvent): void; cancel(): void },
    first: PointerEvent,
  ): void {
    const end = (event: PointerEvent): void => {
      this.endGesture();
      handlers.end(event);
    };
    const cancel = (): void => {
      this.endGesture();
      handlers.cancel();
    };
    const key = (event: KeyboardEvent): void => {
      if (event.key === "Escape") cancel();
    };
    window.addEventListener("pointermove", handlers.move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", key);
    this.gesture = () => {
      window.removeEventListener("pointermove", handlers.move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", key);
    };
    handlers.move(first);
  }

  private onPointerDown(event: PointerEvent): void {
    if (!this.track || event.button !== 0 || this.gesture) return;
    event.preventDefault();
    this.plot.focus({ preventScroll: true });
    this.plot.classList.add("sae-clicked"); // Chromium draws the focus ring after a click too, if the user typed before
    if (event.shiftKey) this.selectGesture(event);
    else if (this.onVoice(event)) this.voiceGesture(event);
    else this.cursorGesture(event);
  }

  /** A click or drag moves the cursor, held inside the selection; playing audio pauses for it and goes on from there (F-GRA-05). */
  private cursorGesture(first: PointerEvent): void {
    const duration = this.track?.duration_ms ?? 0;
    const startMs = this.msAt(first.clientX);
    const resume = this.host.suspend(this.field);
    const at = (moved: PointerEvent): number => Math.round(clampToRange(this.msAt(moved.clientX), this.selection));
    this.drag(
      {
        move: (moved) => {
          this.cursorMs = at(moved);
          this.placeCursor();
        },
        end: (released) => {
          const rawMs = Math.round(Math.max(0, Math.min(duration, this.msAt(released.clientX))));
          const selection = this.selection;
          // A click outside the selection grows it to there (F-GRA-06); the cursor goes to the click itself.
          const grown =
            selection && isClick(first.clientX, released.clientX, startMs, rawMs) ? expandRange(selection, rawMs, duration) : null;
          const ms = grown ? rawMs : at(released);
          this.cursorMs = this.anchorMs = ms;
          this.placeCursor();
          this.host.moved(this.field, grown ? { cursorMs: ms, selection: grown } : { cursorMs: ms }, resume);
          if (grown) this.syncSelection();
        },
        cancel: () => {
          this.cursorMs = this.anchorMs;
          this.placeCursor();
          if (resume) this.host.resume(this.field);
        },
      },
      first,
    );
  }

  /** Shift and a drag make a selection (4 px and 50 ms at least); a Shift-click clears it. */
  private selectGesture(first: PointerEvent): void {
    const duration = this.track?.duration_ms ?? 0;
    const startMs = this.msAt(first.clientX);
    let resume: boolean | null = null; // set once the drag is real: only then does playback pause
    const stop = (): void => {
      resume ??= this.host.suspend(this.field);
    };
    const rangeAt = (moved: PointerEvent): Range | null => {
      const ms = this.msAt(moved.clientX);
      return isClick(first.clientX, moved.clientX, startMs, ms) ? null : normalizeRange(startMs, ms, duration);
    };
    this.drag(
      {
        move: (moved) => {
          const range = rangeAt(moved);
          if (range) stop();
          this.setDraft(range);
        },
        end: (released) => {
          const range = rangeAt(released);
          this.setDraft(null);
          if (!range) {
            const clicked = isClick(first.clientX, released.clientX, startMs, this.msAt(released.clientX));
            if (clicked) this.host.moved(this.field, { selection: null }, false);
            if (resume) this.host.resume(this.field);
            this.syncSelection();
            return;
          }
          stop();
          this.commit(range, range.startMs, resume === true);
        },
        cancel: () => {
          this.setDraft(null);
          if (resume) this.host.resume(this.field);
        },
      },
      first,
    );
  }

  /** Dragging a handle moves that edge; a start edge takes the cursor along. */
  private resizeGesture(first: PointerEvent, edge: "start" | "end"): void {
    const selection = this.selection;
    if (!this.track || !selection || this.gesture) return;
    first.preventDefault();
    first.stopPropagation();
    const duration = this.track.duration_ms;
    const resume = this.host.suspend(this.field);
    const rangeAt = (moved: PointerEvent): Range | null => resizeRange(selection, edge, this.msAt(moved.clientX), duration);
    this.drag(
      {
        move: (moved) => {
          const range = rangeAt(moved);
          this.setDraft(range);
          if (range && edge === "start") {
            this.cursorMs = range.startMs;
            this.placeCursor();
          }
        },
        end: (released) => {
          const range = rangeAt(released);
          this.setDraft(null);
          if (!range) return;
          const cursor = edge === "start" || resume ? range.startMs : clampToRange(this.anchorMs, range);
          this.commit(range, cursor, resume);
        },
        cancel: () => {
          this.setDraft(null);
          this.cursorMs = this.anchorMs;
          this.placeCursor();
          if (resume) this.host.resume(this.field);
        },
      },
      first,
    );
  }

  private setDraft(range: Range | null): void {
    const started = performance.now();
    this.draft = range;
    this.placeSelection();
    this.selectionFrameMs = performance.now() - started;
  }

  /** The selection becomes ``range`` with the cursor at ``cursorMs``. */
  private commit(range: Range, cursorMs: number, resume: boolean): void {
    this.cursorMs = this.anchorMs = cursorMs;
    this.placeCursor();
    this.host.moved(this.field, { selection: range, cursorMs }, resume);
    this.syncSelection();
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
    const { left, width } = boxOf(this.cursor);
    return { cursorMs: this.cursorMs, cursorX: (left + width / 2) * sizeNow() };
  }

  // Where the plot's time axis is, as pointer events count.
  private plotBox(): { left: number; width: number } {
    const size = sizeNow();
    return {
      left: (boxOf(this.canvas).left + SIDE * this.scale) * size,
      width: (this.logical - 2 * SIDE) * this.scale * size,
    };
  }

  // The cursor's time and the pitch there, which the flag shows lighter.
  private flagText(): readonly [string, string] {
    const track = this.track;
    if (!track) return ["", ""];
    const hz = pitchAt(track, this.cursorMs);
    return [formatTime(this.cursorMs, this.totalMs), `/ ${hz === null ? "--" : Math.round(hz)} Hz`];
  }

  private placeCursor(): void {
    // A cursor outside the zoomed view is hidden, with its flag; it stays where it is for when the view returns.
    const inView = this.track !== null && this.cursorMs >= this.view.startMs && this.cursorMs <= this.view.endMs;
    if (this.cursor.hidden === inView) this.cursor.hidden = this.flag.hidden = !inView;
    if (!inView) return;
    const scale = this.scale;
    const x = this.x(this.cursorMs) * scale;
    const style = this.cursor.style;
    style.top = `${this.offset + TOP * scale}px`;
    style.height = `${(BASE - TOP) * scale}px`;
    style.transform = `translate3d(${x - 0.75}px,0,0)`;
    const [time, pitch] = this.flagText();
    const shown = this.flag.firstChild as Text;
    if (shown.data !== time) shown.data = time;
    if (this.flagPitch.textContent !== pitch) this.flagPitch.textContent = pitch;
    const right = Math.max(
      SIDE * scale,
      this.width - SIDE * scale - FLAG_WIDTH,
    );
    const left = Math.min(right, Math.max(SIDE * scale, x - FLAG_WIDTH / 2));
    this.flag.style.transform = `translate3d(${left}px,${Math.max(0, this.offset + TOP * scale - FLAG_HEIGHT - 1)}px,0)`;
  }

  // --- F-GRA-04: zoom and pan ---------------------------------------------------------------------------

  private limits(): { maxSpanMs: number } {
    return { maxSpanMs: maxSpanMs(this.width > 0 ? (this.logical - 2 * SIDE) * this.scale : 0) };
  }

  /** The graph is gone: its waiting wheel events and scroller update have nothing left to draw. */
  dispose(): void {
    this.countdown(0);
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
    if (this.track) this.setView(normalizeViewport(startMs, endMs, this.totalMs));
  }

  private zoomBy(factor: number): void {
    this.setView(zoomViewport(this.view, this.cursorMs, factor, this.limits()));
  }

  fit(): void {
    if (this.track) this.setView(fullViewport(this.totalMs));
  }

  /** The view that fits ``startMs``..``endMs`` with 10 % of padding. */
  zoomToRange(startMs: number, endMs: number): void {
    if (this.track) this.setView(zoomToRange(startMs, endMs, this.totalMs, this.limits()));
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
    if (key === "Backspace" && event.target === this.plot && this.host.partial(this.field)) this.commands.cut(this.field, "delete-selection");
    else if (key === " " && event.target === this.plot && this.field.root.previousElementSibling?.matches(".field-container")) {
      // In the editor only: in a review Space is Anki's (SPEC C20).
      if (!event.repeat && !this.host.busy) this.host.playPause(this.field);
    } else if (key === "+" || key === "=") this.zoomBy(ZOOM_FACTOR);
    else if (key === "-" || key === "_") this.zoomBy(1 / ZOOM_FACTOR);
    else if (key === "0") this.fit();
    else if ((key === "ArrowLeft" || key === "ArrowRight") && event.altKey && this.recorded?.runs.length)
      this.moveVoice(this.recorded.startMs + (key === "ArrowLeft" ? -10 : 10), true); // SPEC C23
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
    const client = scroller.clientWidth || boxOf(scroller).width || 1;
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
    const scale = track && pitchScale(this.pitchBounds());
    const box = this.plotBox();
    return {
      hidden: this.node.hidden !== false || !this.node.isConnected,
      hasTrack: track !== null,
      durationMs: this.totalMs,
      targetDurationMs: track?.duration_ms ?? 0,
      take: null, // recording.ts's
      sourceFilename: track?.filename ?? null,
      decoder: track?.decoder ?? null,
      pitchPaths: model?.paths.length ?? 0,
      pitchPoints: model?.pitchPoints ?? 0,
      pitchLine: scale && model ? model.paths.flat().map(([ms, hz]) => [ms, scale(hz)] as const) : [],
      intensityPoints: model?.intensityPoints ?? 0,
      cursorVisible: track !== null && !this.cursor.hidden,
      cursorMs: this.cursorMs,
      anchorMs: this.anchorMs,
      cursorX: this.cursor.hidden ? 0 : (boxOf(this.cursor).left + 0.75) * sizeNow(),
      progressMs: this.live ? this.cursorMs : this.anchorMs,
      flag: this.flagText().join(" "),
      viewportStartMs: this.view.startMs,
      viewportEndMs: this.view.endMs,
      xAxisLabels: track ? axisLabels(this.totalMs, this.view.startMs, this.view.endMs) : [],
      yAxisLabels: track ? pitchAxisLabels(...this.pitchBounds()) : [],
      selection: track ? this.selection : null,
      markersMs: this.markers ? [...this.markersMs()] : [],
      draft: this.draft,
      startHandleVisible: !this.handles.start.hidden,
      endHandleVisible: !this.handles.end.hidden,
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
        selectionMs: this.selectionFrameMs,
        zoomMs: this.zoomFrameMs,
        paints: this.paints,
      },
    };
  }
}
