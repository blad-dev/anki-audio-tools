// Cursor, selection and the playback window (F-GRA-05, F-GRA-06, F-PLY-02, F-PLY-04): the pure model, ported from the
// original's selection-state.ts and playback-state.ts. Both bundles use it, each with its own copy.

export const MIN_SELECTION_MS = 50;
export const DRAG_THRESHOLD_PX = 4;

export interface Range {
  startMs: number;
  endMs: number;
}

const clamp = (ms: number, durationMs: number): number => Math.max(0, Math.min(Number(ms) || 0, Math.max(0, durationMs)));

/** ``a``..``b`` in order, rounded, inside the clip and at least 50 ms long (the whole clip may be shorter); else null. */
export function normalizeRange(a: number, b: number, durationMs: number): Range | null {
  const start = clamp(Math.min(a, b), durationMs);
  const end = clamp(Math.max(a, b), durationMs);
  const whole = durationMs > 0 && start <= 0 && end >= durationMs;
  if (!(durationMs > 0) || (!whole && end - start < MIN_SELECTION_MS)) return null;
  return { startMs: Math.round(start), endMs: Math.round(end) };
}

/** A gesture of under 4 px or under 50 ms is a click (F-GRA-06). */
export function isClick(startX: number, endX: number, startMs: number, endMs: number): boolean {
  return Math.abs(endX - startX) < DRAG_THRESHOLD_PX || Math.abs(endMs - startMs) < MIN_SELECTION_MS;
}

/** The range grown to ``pointMs`` when that lies outside it; null when inside. */
export function expandRange(range: Range, pointMs: number, durationMs: number): Range | null {
  const point = clamp(pointMs, durationMs);
  if (point < range.startMs) return normalizeRange(point, range.endMs, durationMs);
  if (point > range.endMs) return normalizeRange(range.startMs, point, durationMs);
  return null;
}

/** The range with one edge dragged to ``edgeMs``: at least 50 ms long, inside the clip. */
export function resizeRange(range: Range, edge: "start" | "end", edgeMs: number, durationMs: number): Range | null {
  if (!(durationMs >= MIN_SELECTION_MS)) return null;
  if (edge === "start") {
    const end = Math.max(MIN_SELECTION_MS, clamp(range.endMs, durationMs));
    return { startMs: Math.round(Math.max(0, Math.min(clamp(edgeMs, durationMs), end - MIN_SELECTION_MS))), endMs: Math.round(end) };
  }
  const start = Math.min(clamp(range.startMs, durationMs), durationMs - MIN_SELECTION_MS);
  return { startMs: Math.round(start), endMs: Math.round(Math.min(durationMs, Math.max(clamp(edgeMs, durationMs), start + MIN_SELECTION_MS))) };
}

/** A cursor is held inside the selection. */
export function clampToRange(ms: number, range: Range | null): number {
  return range ? Math.max(range.startMs, Math.min(ms, range.endMs)) : ms;
}

/**
 * What Play plays: from the cursor to the end of the selection, or of the clip. A cursor outside the selection, or at
 * its end, starts at the selection's start; one at the clip's end starts at 0.
 */
export function playbackWindow(cursorMs: number, selection: Range | null, durationMs: number): Range {
  if (selection) {
    const inside = cursorMs >= selection.startMs && cursorMs < selection.endMs;
    return { startMs: inside ? cursorMs : selection.startMs, endMs: selection.endMs };
  }
  return { startMs: cursorMs < durationMs ? cursorMs : 0, endMs: durationMs };
}

/**
 * Where Back and Forward move the selection (F-CHO-03): its start goes to the marker before or after it, its end stays.
 * Without a selection Back takes the last marker, up to the clip's end. Null when there is no such marker.
 */
export function stepStart(markers: readonly number[], selection: Range | null, direction: "previous" | "next", durationMs: number): Range | null {
  const endMs = selection?.endMs ?? durationMs;
  const from = selection ? Math.round(selection.startMs) : Infinity;
  const fits = markers.filter((ms) => ms + MIN_SELECTION_MS <= endMs);
  const startMs = direction === "next" ? fits.find((ms) => ms > from) : fits.filter((ms) => ms < from).pop();
  return startMs === undefined ? null : { startMs, endMs };
}
