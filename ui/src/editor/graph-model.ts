// The graph's calculations: its geometry, axis labels, the pitch line and the intensity's columns. No DOM.
import type {
  GraphEvent,
} from "../shared/contracts";
import { t } from "../shared/t";

// The original's SVG geometry (viewBox 620×150, scaled down below 620 px): the plot runs from y 28 to its
// baseline at 116, 10 px in from each side; time labels sit at y 142.
export const WIDTH = 620;
export const HEIGHT = 150;
export const SIDE = 10;
export const TOP = 28;
export const BASE = 116;
export const FLAG_WIDTH = 82;
export const FLAG_HEIGHT = 20;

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

export function axisTicks(durationMs: number, startMs: number, endMs: number): Array<readonly [number, string]> {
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
export function pitchScale([lowest, highest]: readonly [number | null, number | null]): (hz: number) => number {
  const low = lowest ?? 0;
  const range = (highest ?? low) - low;
  return (hz) => (range > 0 ? BASE - ((hz - low) / range) * (BASE - TOP) : (BASE + TOP) / 2);
}

