// Cursor, selection and the playback window (F-GRA-05, F-GRA-06, F-PLY-02, F-PLY-04): the pure model, ported from
// the original's selection-state.ts, playback-state.ts and viewport-actions.ts.
import { describe, expect, it } from "vitest";

import {
  clampToRange,
  expandRange,
  isClick,
  MIN_SELECTION_MS,
  normalizeRange,
  playbackWindow,
  resizeRange,
  stepStart,
} from "../src/editor/region";
import { fullViewport, playbackFollow } from "../src/editor/viewport";

describe("a selection range", () => {
  it("is ordered, rounded and kept inside the clip", () => {
    expect(normalizeRange(900.4, 100.2, 2000)).toEqual({ startMs: 100, endMs: 900 });
    expect(normalizeRange(-50, 5000, 2000)).toEqual({ startMs: 0, endMs: 2000 });
  });

  it("must last 50 ms, unless it covers the whole clip", () => {
    expect(MIN_SELECTION_MS).toBe(50);
    expect(normalizeRange(100, 149, 2000)).toBeNull();
    expect(normalizeRange(100, 150, 2000)).toEqual({ startMs: 100, endMs: 150 });
    expect(normalizeRange(0, 30, 30)).toEqual({ startMs: 0, endMs: 30 });
    expect(normalizeRange(0, 30, 2000)).toBeNull(); // short at either end of the clip is still short
    expect(normalizeRange(1980, 2000, 2000)).toBeNull();
    expect(normalizeRange(10, 20, 0)).toBeNull();
    expect(normalizeRange(0, 0, 0)).toBeNull();
    expect(normalizeRange(10, 20, Number.NaN)).toBeNull(); // a clip whose length isn't known yet
  });

  it("is a click, not a drag, under 4 px or under 50 ms", () => {
    expect(isClick(100, 103, 100, 900)).toBe(true);
    expect(isClick(100, 104, 100, 900)).toBe(false);
    expect(isClick(100, 300, 100, 140)).toBe(true);
    expect(isClick(100, 300, 100, 150)).toBe(false);
  });

  it("grows to a point clicked outside it, and stays when the point is inside", () => {
    const range = { startMs: 500, endMs: 900 };
    expect(expandRange(range, 1200, 2000)).toEqual({ startMs: 500, endMs: 1200 });
    expect(expandRange(range, 100, 2000)).toEqual({ startMs: 100, endMs: 900 });
    for (const inside of [500, 700, 900]) expect(expandRange(range, inside, 2000)).toBeNull();
  });

  it("resizes at one edge, never below 50 ms and never past the clip", () => {
    const range = { startMs: 500, endMs: 900 };
    expect(resizeRange(range, "start", 300, 2000)).toEqual({ startMs: 300, endMs: 900 });
    expect(resizeRange(range, "start", 880, 2000)).toEqual({ startMs: 850, endMs: 900 });
    expect(resizeRange(range, "end", 2500, 2000)).toEqual({ startMs: 500, endMs: 2000 });
    expect(resizeRange(range, "end", 510, 2000)).toEqual({ startMs: 500, endMs: 550 });
    expect(resizeRange({ startMs: 1980, endMs: 2000 }, "end", 2000, 2000)).toEqual({ startMs: 1950, endMs: 2000 });
  });

  it("can't be resized in a clip shorter than 50 ms, and only be all of one that long", () => {
    expect(resizeRange({ startMs: 0, endMs: 40 }, "end", 20, 40)).toBeNull();
    expect(resizeRange({ startMs: 0, endMs: 50 }, "end", 20, 50)).toEqual({ startMs: 0, endMs: 50 });
  });

  it("steps only to markers that leave 50 ms before its end", () => {
    expect(stepStart([0, 500, 950, 980], null, "previous", 1000)).toEqual({ startMs: 950, endMs: 1000 });
    expect(stepStart([0, 951], null, "previous", 1000)).toEqual({ startMs: 0, endMs: 1000 });
  });
});

describe("the cursor and the playback window", () => {
  it("is held inside the selection", () => {
    expect(clampToRange(50, { startMs: 100, endMs: 200 })).toBe(100);
    expect(clampToRange(250, { startMs: 100, endMs: 200 })).toBe(200);
    expect(clampToRange(150, { startMs: 100, endMs: 200 })).toBe(150);
    expect(clampToRange(150, null)).toBe(150);
  });

  it("plays from the cursor to the clip's end when nothing is selected", () => {
    expect(playbackWindow(700, null, 1000)).toEqual({ startMs: 700, endMs: 1000 });
    expect(playbackWindow(1000, null, 1000)).toEqual({ startMs: 0, endMs: 1000 });
  });

  it("plays a selection from the cursor inside it, else from its start, to its end", () => {
    const selection = { startMs: 400, endMs: 800 };
    expect(playbackWindow(500, selection, 1000)).toEqual({ startMs: 500, endMs: 800 });
    expect(playbackWindow(100, selection, 1000)).toEqual({ startMs: 400, endMs: 800 });
    expect(playbackWindow(900, selection, 1000)).toEqual({ startMs: 400, endMs: 800 });
    expect(playbackWindow(800, selection, 1000)).toEqual({ startMs: 400, endMs: 800 });
  });
});

describe("following playback in a zoomed view", () => {
  const view = { startMs: 1000, endMs: 2000, durationMs: 4000 };

  it("leaves a whole-clip view alone, and a cursor in the first 88 % of the view", () => {
    expect(playbackFollow(fullViewport(4000), 3900)).toBeNull();
    expect(playbackFollow(view, 1000)).toBeNull();
    expect(playbackFollow(view, 1500)).toBeNull();
    expect(playbackFollow(view, 1880)).toBeNull();
  });

  it("pans so a cursor past 88 % of the view sits at 88 %", () => {
    expect(playbackFollow(view, 1950)).toEqual({ startMs: 1070, endMs: 2070, durationMs: 4000 }); // still in the view
    expect(playbackFollow(view, 2100)).toEqual({ startMs: 1220, endMs: 2220, durationMs: 4000 });
  });

  it("pans so a cursor before the view sits at 12 %", () => {
    expect(playbackFollow(view, 500)).toEqual({ startMs: 380, endMs: 1380, durationMs: 4000 });
  });

  it("stays inside the clip", () => {
    expect(playbackFollow(view, 3990)).toEqual({ startMs: 3000, endMs: 4000, durationMs: 4000 });
    expect(playbackFollow(view, 0)).toEqual({ startMs: 0, endMs: 1000, durationMs: 4000 });
  });
});
