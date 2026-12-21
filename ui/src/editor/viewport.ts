// The graph's time viewport (F-GRA-04): which part of the clip the plot shows. A pure model, ported from the
// original's time-viewport.ts, so the frame that zooms or pans only does arithmetic and one paint.

export interface Viewport {
  startMs: number;
  endMs: number;
  durationMs: number;
}

export interface ViewportLimits {
  /** The widest view allowed; the original's limit of 25 ms per plot pixel when zooming out. */
  maxSpanMs?: number;
}

export const MIN_VIEW_MS = 250;
export const ZOOM_FACTOR = 1.25;
export const SELECTION_PADDING = 0.1;
export const MAX_MS_PER_PIXEL = 25;
export const WHEEL_PAN = 0.0015;
export const WHEEL_ZOOM = 0.0015;
export const WHEEL_ZOOM_MAX_DELTA = 300;
export const KEY_PAN = 0.2;

const finite = (value: number): number => (Number.isFinite(value) ? value : 0);

export function fullViewport(durationMs: number): Viewport {
  const duration = Math.max(0, finite(durationMs));
  return { startMs: 0, endMs: duration, durationMs: duration };
}

/** The widest view for a plot ``plotPx`` wide; an unmeasured plot counts as 600 px. */
export function maxSpanMs(plotPx: number): number {
  return Math.round((plotPx > 0 ? plotPx : 600) * MAX_MS_PER_PIXEL);
}

export const spanOf = (view: Viewport): number => Math.max(0, view.endMs - view.startMs);
export const isFull = (view: Viewport): boolean => view.startMs <= 0 && view.endMs >= view.durationMs;
export const canPan = (view: Viewport): boolean => view.durationMs > 0 && spanOf(view) < view.durationMs;
export const sameViewport = (a: Viewport, b: Viewport): boolean =>
  a.startMs === b.startMs && a.endMs === b.endMs && a.durationMs === b.durationMs;

/** A view of ``startMs``..``endMs`` as wide as asked, between 250 ms and the limit (never wider than the clip), kept inside the clip. */
export function normalizeViewport(startMs: number, endMs: number, durationMs: number, limits: ViewportLimits = {}): Viewport {
  const duration = Math.max(0, finite(durationMs));
  if (duration <= 0) return fullViewport(0);
  const low = Math.min(finite(startMs), finite(endMs));
  const high = Math.max(finite(startMs), finite(endMs));
  const widest = Math.min(duration, Math.max(MIN_VIEW_MS, limits.maxSpanMs && limits.maxSpanMs > 0 ? limits.maxSpanMs : Infinity));
  const span = Math.min(widest, Math.max(Math.min(MIN_VIEW_MS, duration), high - low));
  const start = span >= duration ? 0 : Math.max(0, Math.min((low + high) / 2 - span / 2, duration - span));
  return { startMs: Math.round(start), endMs: Math.round(start + span), durationMs: duration };
}

/** Zoomed by ``factor`` (> 1 in) with ``anchorMs`` staying where it is on the plot. */
export function zoomViewport(view: Viewport, anchorMs: number, factor: number, limits: ViewportLimits = {}): Viewport {
  const span = spanOf(view);
  if (span <= 0) return fullViewport(view.durationMs);
  if (!(factor > 0) || factor === 1) return normalizeViewport(view.startMs, view.endMs, view.durationMs, limits);
  const next = normalizeViewport(0, span / factor, view.durationMs, limits);
  const nextSpan = next.endMs - next.startMs;
  const anchor = Math.max(view.startMs, Math.min(finite(anchorMs), view.endMs));
  const start = anchor - nextSpan * ((anchor - view.startMs) / span);
  return normalizeViewport(start, start + nextSpan, view.durationMs, limits);
}

/** Zoomed around the point ``ratio`` (0..1) along the plot. */
export function zoomAround(view: Viewport, ratio: number, factor: number, limits: ViewportLimits = {}): Viewport {
  const at = Math.max(0, Math.min(1, Number(ratio) || 0));
  return zoomViewport(view, view.startMs + at * spanOf(view), factor, limits);
}

export function panViewport(view: Viewport, deltaMs: number): Viewport {
  const span = spanOf(view);
  if (span <= 0 || span >= view.durationMs) return fullViewport(view.durationMs);
  const start = Math.max(0, Math.min(view.startMs + finite(deltaMs), view.durationMs - span));
  return normalizeViewport(start, start + span, view.durationMs);
}

/** The view that fits ``startMs``..``endMs`` with 10 % of padding on both sides. */
export function zoomToRange(startMs: number, endMs: number, durationMs: number, limits: ViewportLimits = {}): Viewport {
  const duration = Math.max(0, finite(durationMs));
  const low = Math.max(0, Math.min(finite(startMs), finite(endMs), duration));
  const high = Math.min(duration, Math.max(finite(startMs), finite(endMs), 0));
  const padded = (high - low) * (1 + 2 * SELECTION_PADDING);
  const middle = (low + high) / 2;
  return normalizeViewport(middle - padded / 2, middle + padded / 2, duration, limits);
}

const FOLLOW_MARGIN = 0.12;

/**
 * The view that follows playback (the original's playbackFollowViewport): a cursor past 88 % of a zoomed view is
 * brought to 88 %, one before the view to 12 %; null when the view stays.
 */
export function playbackFollow(view: Viewport, cursorMs: number): Viewport | null {
  const span = spanOf(view);
  if (view.durationMs <= 0 || span >= view.durationMs) return null;
  if (cursorMs >= view.startMs && cursorMs <= view.endMs && cursorMs <= view.startMs + span * (1 - FOLLOW_MARGIN)) return null;
  const ratio = cursorMs < view.startMs ? FOLLOW_MARGIN : 1 - FOLLOW_MARGIN;
  const next = panViewport(view, cursorMs - span * ratio - view.startMs);
  return sameViewport(view, next) ? null : next;
}

/** What one wheel event zooms by: e^(−delta · 0.0015), the delta capped at ±300. */
export function wheelZoomFactor(deltaY: number): number {
  const delta = Math.max(-WHEEL_ZOOM_MAX_DELTA, Math.min(WHEEL_ZOOM_MAX_DELTA, finite(Number(deltaY))));
  return Math.exp(-delta * WHEEL_ZOOM);
}

/**
 * The frames to draw for ``startMs``..``endMs``: the half-open index range of the visible ones and one more beside
 * each edge, so lines run out of the plot. ``times`` ascend.
 */
export function visibleSlice(times: ArrayLike<number>, startMs: number, endMs: number): [number, number] {
  const length = times.length;
  const firstAtLeast = (limit: number, strict: boolean): number => {
    let low = 0;
    let high = length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (strict ? times[middle] <= limit : times[middle] < limit) low = middle + 1;
      else high = middle;
    }
    return low;
  };
  const first = Math.max(0, firstAtLeast(startMs, false) - 1);
  const last = Math.min(length, firstAtLeast(endMs, true) + 1);
  return [Math.min(first, last), last];
}
