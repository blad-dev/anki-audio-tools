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
import type { FieldControls, GraphState, MenuHost } from "./shared";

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
};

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
  ".sae-graph{flex:1 0 100%;display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-areas:'actions graph' '. settings';" +
  "gap:4px 8px;align-items:center;color:var(--fg,inherit)}" +
  ".sae-graph-actions{grid-area:actions}.sae-graph-plot{grid-area:graph;position:relative;min-width:0}" +
  ".sae-graph-plot>canvas{display:block;width:100%}" +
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

// Start, middle and end; a label equal to the one before it is left out.
export function axisLabels(durationMs: number): string[] {
  return axisTicks(durationMs).map(([, label]) => label);
}

function axisTicks(durationMs: number): Array<readonly [number, string]> {
  const ticks: Array<readonly [number, string]> = [];
  for (const ms of [0, durationMs / 2, durationMs]) {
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
  private cursorMs = 0;
  // What the last paint used: the plot's CSS width, the logical width (≥ 620) and the scale between them.
  private width = 0;
  private logical = WIDTH;
  private scale = 1;
  private color = "";
  private redrawnAt = 0;
  private paintedAt = 0;
  private drawMs = 0;
  private cursorFrameMs = 0;

  constructor(
    private readonly field: FieldControls,
    host: MenuHost,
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
    const canvas = (this.canvas = document.createElement("canvas"));
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", GRAPH_TEXT.imageAria);
    canvas.style.height = `${HEIGHT}px`; // at full width; without it the first drawing changes the layout again
    this.cursor = document.createElement("div");
    this.cursor.className = "sae-graph-cursor";
    this.flag = document.createElement("div");
    this.flag.className = "sae-graph-flag";
    plot.append(canvas, this.cursor, this.flag);
    node.append(actions, plot, this.settings(host));
    field.status.before(node);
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
    this.cursorMs = 0;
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
    this.cursorMs = 0;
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
    this.canvas.style.height = `${height}px`;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    const context = this.canvas.getContext("2d");
    if (context && width > 0) this.paint(context, track, model, ratio);
    this.placeCursor();
    this.redrawnAt = performance.now();
    this.drawMs = this.redrawnAt - started;
  }

  private x(ms: number): number {
    const duration = Math.max(1, this.track?.duration_ms ?? 1);
    return SIDE + (ms / duration) * (this.logical - 2 * SIDE);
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
    // Intensity: an area up from the baseline (0..1 of the plot's height).
    const times = track.times_ms;
    if (times.length) {
      context.globalAlpha = 0.12;
      context.beginPath();
      context.moveTo(this.x(times[0]), BASE);
      const peaks = columnPeaks(
        times.map((ms) => this.x(ms) * scale),
        track.intensity,
      );
      for (const [x, value] of peaks)
        context.lineTo(x / scale, BASE - value * (BASE - TOP));
      context.lineTo(this.x(times[times.length - 1]), BASE);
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
      path.forEach(([ms, hz], index) =>
        index ? line.lineTo(this.x(ms), y(hz)) : line.moveTo(this.x(ms), y(hz)),
      );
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
    // The time axis: three ticks with their labels.
    context.globalAlpha = 0.8;
    context.lineWidth = 1;
    context.font = "11px sans-serif";
    const ticks = axisTicks(track.duration_ms);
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
    context.globalAlpha = 1;
  }

  setCursor(ms: number): void {
    const duration = this.track?.duration_ms ?? 0;
    const started = performance.now();
    this.cursorMs = Math.min(duration, Math.max(0, ms));
    this.placeCursor();
    this.cursorFrameMs = performance.now() - started;
  }

  /** The cursor where a click at ``clientX`` puts it. */
  setCursorAtClientX(
    clientX: number,
  ): { cursorMs: number; cursorX: number } | null {
    if (!this.track) return null;
    const { left, width } = this.plotBox();
    const ratio = width > 0 ? (clientX - left) / width : 0;
    this.setCursor(ratio * this.track.duration_ms);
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
      progressMs: 0,
      flag: this.flagText(),
      xAxisLabels: track ? axisLabels(track.duration_ms) : [],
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
      },
    };
  }
}
