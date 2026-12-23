// The marker strip over the graph and the four buttons that move a selection's edge from marker to marker (F-GRA-07,
// F-CHO-01). Only there when the settings turn them on; the practice buttons will use the same markers.
import { MIN_SELECTION_MS, type Range } from "./region";
import type { FieldControls, Mark } from "./shared";
import { sizeNow } from "./size";
import { t } from "../shared/t";

export type Edge = "start" | "end";
export type Direction = "previous" | "next";
/** Where the plot shows things now, in CSS px from its top left corner. */
export interface PlotPlace {
  startMs: number; // the part of the clip in view
  endMs: number;
  left: number;
  right: number;
  top: number;
  bottom: number;
  scale: number;
  x(ms: number): number;
}

const HIT_MS = 35;
const STRIP_HEIGHT = 18;
const COLOR = "#2f80ed";
// Around the strip's canvas, for the parts of the outermost markers that reach over its edge.
const EDGE = 5;
// Below this width of the selection its two inner buttons would overlap.
const INNER_ROOM = 52;

const TEXT = {
  strip: t`Chorusing marker row`,
  stripTitle: t`Place or remove temporary start markers for selected-repeat practice.`,
  previous: t`No earlier marker is available.`,
  next: t`No later marker is available.`,
  crosses: t`That marker would cross the other selection edge.`,
  short: t`That marker would make the selection too short.`,
};

const SHIFTS: Readonly<Record<Edge, Readonly<Record<Direction, string>>>> = {
  start: { previous: t`Move selection start to previous marker`, next: t`Move selection start to next marker` },
  end: { previous: t`Move selection end to previous marker`, next: t`Move selection end to next marker` },
};

export const MARKERS_STYLE =
  ".sae-marker-strip{position:absolute;box-sizing:border-box;border:1px solid color-mix(in srgb,var(--sae-border) 72%,transparent);background:var(--canvas-elevated,#fff);cursor:pointer}" +
  ".sae-marker-strip>*{position:absolute;pointer-events:none}" +
  `.sae-marker-strip>i{box-sizing:border-box;border:2px solid ${COLOR};border-radius:5px;background:var(--canvas,Canvas)}` +
  ".sae-graph .sae-shift{position:absolute;left:0;top:0;z-index:4;display:grid;place-items:center;box-sizing:border-box;width:18px;height:18px;margin:0;padding:0;border:1px solid var(--sae-border);" +
  "border-radius:999px;background:transparent;color:inherit;cursor:pointer}" +
  ".sae-graph .sae-shift[hidden],.sae-marker-strip[hidden]{display:none}" +
  ".sae-graph .sae-shift:is(:hover,:focus-visible):not(:disabled,[aria-disabled=true]){background:var(--button-bg,var(--canvas,Canvas));box-shadow:0 0 0 2px color-mix(in srgb,var(--sae-accent) 24%,transparent);margin-top:-1px}" +
  ".sae-graph .sae-shift:is(:disabled,[aria-disabled=true]){opacity:.58;cursor:default}" +
  ".sae-shift>span{border:4px solid transparent;border-width:4px 0}.sae-shift[data-direction=next]>span{border-left:6px solid}.sae-shift[data-direction=previous]>span{border-right:6px solid}";

/** One marker every ``intervalMs`` from the clip's start, none at its end. */
export function defaultMarkers(durationMs: number, intervalMs: number): number[] {
  const markers: number[] = [];
  for (let ms = 0; ms < durationMs; ms += intervalMs) markers.push(ms);
  return markers;
}

/** Takes away the marker at ``ms``, or else puts one there. */
export function toggleMarker(markers: readonly number[], ms: number): number[] {
  const hit = markers.findIndex((marker) => Math.abs(marker - ms) <= HIT_MS);
  if (hit >= 0) return markers.filter((_, index) => index !== hit);
  return [...markers, Math.round(ms)].sort((a, b) => a - b);
}

/** The selection with ``edge`` on the nearest marker in ``direction``, or why it can't go there. */
export function shiftEdge(selection: Range, edge: Edge, direction: Direction, markers: readonly number[]): Range | string {
  const from = Math.round(edge === "start" ? selection.startMs : selection.endMs);
  const to = direction === "next" ? markers.find((ms) => ms > from) : [...markers].reverse().find((ms) => ms < from);
  if (to === undefined) return TEXT[direction];
  const range = edge === "start" ? { startMs: to, endMs: Math.round(selection.endMs) } : { startMs: Math.round(selection.startMs), endMs: to };
  const length = range.endMs - range.startMs;
  return length <= 0 ? TEXT.crosses : length < MIN_SELECTION_MS ? TEXT.short : range;
}

export class Markers {
  private readonly strip = document.createElement("div");
  private readonly end = document.createElement("i");
  private readonly canvas = document.createElement("canvas");
  private readonly buttons: Array<{ node: HTMLButtonElement; edge: Edge; direction: Direction; name: string }> = [];
  private drawn = "";
  private file: string | null = null;

  constructor(
    field: FieldControls,
    plot: HTMLElement,
    private readonly intervalMs: number,
    private readonly shown: { strip: boolean; shift: boolean },
    private readonly mark: () => Mark,
    private readonly on: { msAt(clientX: number): number; changed(): void; move(range: Range): void },
  ) {
    const strip = this.strip;
    strip.className = "sae-marker-strip";
    strip.dataset.testid = `sae-marker-strip-${field.ord}`;
    strip.setAttribute("role", "group");
    strip.setAttribute("aria-label", TEXT.strip);
    strip.title = TEXT.stripTitle;
    strip.dataset.saeTip = "below"; // above, it would hide the toolbar
    strip.hidden = true;
    strip.append(this.end, this.canvas);
    strip.addEventListener("pointerdown", (event) => {
      event.stopPropagation(); // the plot below would place the cursor
      if (event.button !== 0 || field.root.dataset.busy === "true") return;
      event.preventDefault();
      const kept = this.mark();
      kept.markers = toggleMarker(kept.markers ?? [], this.on.msAt(event.clientX));
      this.on.changed();
    });
    plot.querySelector("canvas")?.after(strip); // under the cursor and its flag
    for (const edge of shown.shift ? (["start", "end"] as const) : [])
      for (const direction of ["previous", "next"] as const) {
        const node = document.createElement("button");
        const name = SHIFTS[edge][direction];
        node.type = "button";
        node.className = "sae-shift";
        node.dataset.direction = direction;
        node.dataset.testid = `sae-selection-shift-${edge}-${direction}-${field.ord}`;
        node.setAttribute("aria-label", name);
        node.hidden = true;
        node.append(document.createElement("span"));
        node.addEventListener("pointerdown", (event) => event.stopPropagation());
        node.addEventListener("mousedown", (event) => event.preventDefault()); // the focus stays where it was
        node.addEventListener("click", () => {
          const { selection, markers } = this.mark();
          const range = selection ? shiftEdge(selection, edge, direction, markers ?? []) : "";
          if (typeof range !== "string") this.on.move(range);
        });
        this.buttons.push({ node, edge, direction, name });
        plot.append(node);
      }
  }

  /** A new graph: another file than the last one's starts with its default markers. */
  show(file: string, durationMs: number): void {
    const mark = this.mark();
    if (this.file !== file || !mark.markers) mark.markers = defaultMarkers(durationMs, this.intervalMs);
    this.file = file;
    this.drawn = "";
  }

  hide(): void {
    this.strip.hidden = true;
    for (const { node } of this.buttons) node.hidden = true;
  }

  /** After every change of the view, the markers or the selection; ``selection`` is null while one is being dragged. */
  place(at: PlotPlace, durationMs: number, selection: Range | null): void {
    if (this.shown.strip) this.placeStrip(at, durationMs);
    const inView = (ms: number): boolean => ms >= at.startMs && ms <= at.endMs;
    const clamp = (ms: number): number => Math.max(at.left, Math.min(at.right, at.x(ms)));
    const tight = selection !== null && clamp(selection.endMs) - clamp(selection.startMs) < INNER_ROOM;
    const top = (at.top + at.bottom) / 2 - 9; // beside the handles' middle: over and under it stand the Hz
    for (const { node, edge, direction, name } of this.buttons) {
      const ms = selection ? (edge === "start" ? selection.startMs : selection.endMs) : -1;
      const inner = (edge === "start") === (direction === "next");
      const shown = selection !== null && inView(ms) && !(inner && tight);
      if (node.hidden === shown) node.hidden = !shown;
      if (!shown || !selection) continue;
      const range = shiftEdge(selection, edge, direction, this.mark().markers ?? []);
      const reason = typeof range === "string" ? range : "";
      node.setAttribute("aria-disabled", String(reason !== ""));
      node.title = reason ? `${name}\n\n${reason}` : name;
      node.style.transform = `translate3d(${at.x(ms) + (direction === "next" ? 7 : -25)}px,${top}px,0)`;
    }
  }

  private placeStrip(at: PlotPlace, durationMs: number): void {
    const markers = this.mark().markers ?? [];
    const ratio = (window.devicePixelRatio || 1) * sizeNow();
    const key = [at.startMs, at.endMs, at.left, at.right, at.top, ratio, ...markers].join();
    this.strip.hidden = false;
    if (key === this.drawn) return; // a selection's drag changes nothing here
    this.drawn = key;
    const height = STRIP_HEIGHT * at.scale;
    const width = at.right - at.left;
    // Inside the strip's 1 px border.
    const px = (node: HTMLElement, left: number, top: number, wide: number, high: number): void => {
      Object.assign(node.style, { left: `${left}px`, top: `${top}px`, width: `${wide}px`, height: `${high}px` });
    };
    px(this.strip, at.left, at.top - height, width, height);
    this.end.hidden = durationMs < at.startMs || durationMs > at.endMs;
    px(this.end, at.x(durationMs) - at.left - 3.5 * at.scale - 2, -2, 7 * at.scale + 2, height + 2);
    px(this.canvas, -EDGE - 1, -EDGE - 1, width + 2 * EDGE, height + 2 * EDGE);
    this.canvas.width = Math.round((width + 2 * EDGE) * ratio);
    this.canvas.height = Math.round((height + 2 * EDGE) * ratio);
    const context = this.canvas.getContext("2d");
    if (!context) return;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.strokeStyle = COLOR;
    context.lineWidth = 3;
    context.lineCap = "round";
    context.beginPath();
    for (const ms of markers) {
      if (ms < at.startMs || ms > at.endMs) continue;
      const x = at.x(ms) - at.left + EDGE;
      context.moveTo(x, EDGE);
      context.lineTo(x, EDGE + height);
    }
    context.stroke();
  }
}
