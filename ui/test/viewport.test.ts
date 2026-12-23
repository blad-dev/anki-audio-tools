// The graph's time viewport (F-GRA-04): the pure model, ported from the original's time-viewport.ts.
import { describe, expect, it } from "vitest";

import {
  canPan,
  fullViewport,
  isFull,
  maxSpanMs,
  panViewport,
  sameViewport,
  visibleSlice,
  wheelZoomFactor,
  zoomAround,
  zoomToRange,
  zoomViewport,
} from "../src/editor/viewport";

describe("the zoom model", () => {
  it("starts as the whole clip", () => {
    expect(fullViewport(4000)).toEqual({ startMs: 0, endMs: 4000, durationMs: 4000 });
    expect(fullViewport(-5)).toEqual({ startMs: 0, endMs: 0, durationMs: 0 });
  });

  it("zooms in by 1.25 around the anchor, which keeps its place in the view", () => {
    const view = zoomViewport(fullViewport(4000), 2000, 1.25);
    expect(view).toEqual({ startMs: 400, endMs: 3600, durationMs: 4000 });
    const near = zoomViewport(fullViewport(4000), 1000, 1.25); // a quarter in stays a quarter in
    expect((1000 - near.startMs) / (near.endMs - near.startMs)).toBeCloseTo(0.25, 2);
  });

  it("keeps the anchor's place in a view that is zoomed in already", () => {
    expect(zoomViewport({ startMs: 1000, endMs: 3000, durationMs: 4000 }, 1500, 2)).toEqual({ startMs: 1250, endMs: 2250, durationMs: 4000 });
  });

  it("stays as it is for a factor that is no zoom", () => {
    const view = { startMs: 1000, endMs: 3000, durationMs: 4000 };
    for (const factor of [1, 0, -2, Number.NaN]) expect(zoomViewport(view, 1500, factor)).toEqual(view);
  });

  it("goes back to the whole clip from a view without any width", () => {
    const none = { startMs: 1000, endMs: 1000, durationMs: 4000 };
    expect(zoomViewport(none, 1000, 1.25)).toEqual(fullViewport(4000));
    expect(panViewport(none, 100)).toEqual(fullViewport(4000));
  });

  it("knows the whole clip from a part of it, whichever end is missing", () => {
    expect(isFull(fullViewport(4000))).toBe(true);
    expect(canPan(fullViewport(4000))).toBe(false);
    for (const [startMs, endMs] of [[0, 3000], [1000, 4000], [1000, 3000]]) {
      const view = { startMs, endMs, durationMs: 4000 };
      expect([isFull(view), canPan(view)]).toEqual([false, true]);
    }
  });

  it("is another view as soon as one end or the clip's length differs", () => {
    const view = { startMs: 1000, endMs: 3000, durationMs: 4000 };
    expect(sameViewport(view, { ...view })).toBe(true);
    for (const other of [{ startMs: 900 }, { endMs: 3100 }, { durationMs: 5000 }]) expect(sameViewport(view, { ...view, ...other })).toBe(false);
  });

  it("never shows less than 250 ms", () => {
    let view = fullViewport(4000);
    for (let index = 0; index < 40; index++) view = zoomViewport(view, 1000, 1.25);
    expect(view.endMs - view.startMs).toBe(250);
    expect(view.startMs).toBeGreaterThanOrEqual(0);
  });

  it("zooms out again, and never past the whole clip", () => {
    const zoomed = zoomViewport(fullViewport(4000), 2000, 1.25);
    expect(zoomViewport(zoomed, 2000, 1 / 1.25)).toEqual(fullViewport(4000));
    expect(zoomViewport(fullViewport(4000), 2000, 1 / 1.25)).toEqual(fullViewport(4000));
    expect(zoomViewport(fullViewport(100), 50, 1.25)).toEqual(fullViewport(100)); // a clip under 250 ms
  });

  it("zooms out at most to 25 ms per pixel, as the original's limit of the zoomed-out density", () => {
    expect(maxSpanMs(600)).toBe(15000);
    expect(maxSpanMs(1000)).toBe(25000);
    expect(maxSpanMs(0)).toBe(15000); // an unmeasured plot counts as 600 px
    const long = fullViewport(60000);
    expect(zoomViewport(long, 30000, 1.25, { maxSpanMs: 15000 })).toEqual({ startMs: 22500, endMs: 37500, durationMs: 60000 });
  });

  it("has no such limit where none is given", () => {
    for (const none of [undefined, 0, -1]) expect(zoomViewport(fullViewport(60000), 0, 0.5, { maxSpanMs: none })).toEqual(fullViewport(60000));
  });

  it("keeps the anchor in its place when the limit narrows the step", () => {
    const view = { startMs: 40000, endMs: 50000, durationMs: 100000 };
    expect(zoomViewport(view, 50000, 0.5, { maxSpanMs: 12000 })).toEqual({ startMs: 38000, endMs: 50000, durationMs: 100000 });
    // a step of nothing only brings the view inside the limit, around its middle
    expect(zoomViewport(view, 40000, 1, { maxSpanMs: 5000 })).toEqual({ startMs: 42500, endMs: 47500, durationMs: 100000 });
  });

  it("pans, stops at both ends, and does nothing on the whole clip", () => {
    const zoomed = zoomViewport(fullViewport(4000), 2000, 1.25);
    expect(panViewport(zoomed, 100)).toMatchObject({ startMs: 500, endMs: 3700 });
    expect(panViewport(zoomed, 5000)).toMatchObject({ startMs: 800, endMs: 4000 });
    expect(panViewport(zoomed, -5000)).toMatchObject({ startMs: 0, endMs: 3200 });
    expect(panViewport(fullViewport(4000), 300)).toEqual(fullViewport(4000));
  });

  it("zooms around a ratio of the plot, as the wheel does", () => {
    const view = zoomAround(fullViewport(4000), 0.25, 1.25);
    expect((1000 - view.startMs) / (view.endMs - view.startMs)).toBeCloseTo(0.25, 2);
  });

  it("fits a range with 10 % of padding on both sides, and keeps it inside the clip", () => {
    expect(zoomToRange(1000, 3000, 4000)).toEqual({ startMs: 800, endMs: 3200, durationMs: 4000 });
    expect(zoomToRange(3000, 1000, 4000)).toEqual({ startMs: 800, endMs: 3200, durationMs: 4000 });
    expect(zoomToRange(0, 400, 4000)).toEqual({ startMs: 0, endMs: 480, durationMs: 4000 });
    expect(zoomToRange(3900, 3950, 4000)).toEqual({ startMs: 3750, endMs: 4000, durationMs: 4000 }); // 250 ms at least
  });

  it("turns a wheel delta into a zoom factor, with the delta capped at 300", () => {
    expect(wheelZoomFactor(0)).toBe(1);
    expect(wheelZoomFactor(-100)).toBeCloseTo(Math.exp(0.15), 6);
    expect(wheelZoomFactor(-9999)).toBeCloseTo(Math.exp(0.45), 6);
    expect(wheelZoomFactor(9999)).toBeCloseTo(Math.exp(-0.45), 6);
    expect(wheelZoomFactor(Number.NaN)).toBe(1);
  });
});

describe("the visible frames", () => {
  const times = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90];

  it("keeps the frames in view and one beside each edge, so lines run out of the plot", () => {
    expect(visibleSlice(times, 25, 55)).toEqual([2, 7]); // 20 … 60
    expect(visibleSlice(times, 0, 90)).toEqual([0, 10]);
    expect(visibleSlice(times, 30, 30)).toEqual([2, 5]);
  });

  it("is empty beside the series and never reads outside it", () => {
    expect(visibleSlice(times, 200, 300)).toEqual([9, 10]);
    expect(visibleSlice([], 0, 100)).toEqual([0, 0]);
  });
});
