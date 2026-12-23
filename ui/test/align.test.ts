// Where a recording goes on the clip's timeline (SPEC C23).
import { describe, expect, it } from "vitest";

import { alignedStart, clampedStart, distanceTo } from "../src/editor/align";

const run = (from: number, to: number) => Array.from({ length: (to - from) / 10 + 1 }, (_, index) => [from + index * 10, 200] as const);

describe("A recording's place", () => {
  it("has its voice start where the clip's does", () => {
    expect(alignedStart([run(400, 700)], [run(650, 900)], 0)).toBe(-250);
    expect(alignedStart([run(400, 700)], [run(100, 300)], 0)).toBe(300);
  });

  it("counts from the cursor, also within the voice", () => {
    expect(alignedStart([run(100, 300), run(900, 1200)], [run(50, 200)], 500)).toBe(850);
    expect(alignedStart([run(100, 1200)], [run(50, 200)], 500)).toBe(450);
  });

  it("does not take a click for the voice", () => {
    expect(alignedStart([run(400, 700)], [run(20, 40), run(300, 500)], 0)).toBe(100);
    expect(alignedStart([run(400, 700)], [run(20, 80), run(300, 500)], 0)).toBe(380); // just long enough
  });

  it("stays at the cursor when one of them has no voice", () => {
    expect(alignedStart([], [run(100, 300)], 500)).toBe(500);
    expect(alignedStart([run(100, 300)], [], 50)).toBe(50);
    expect(alignedStart([run(100, 300)], [run(100, 300)], 290)).toBe(290); // it ends right there
  });

  it("can be moved only as far as some of its voice stays in sight", () => {
    const take = [run(100, 200), run(300, 500)];
    expect(clampedStart(-5000, take, 1000)).toBe(-440);
    expect(clampedStart(5000, take, 1000)).toBe(840);
    expect(clampedStart(123.4, take, 1000)).toBe(123);
    expect(clampedStart(123.4, [], 1000)).toBe(123.4);
  });
});

describe("The pointer's distance from the line", () => {
  const at = ([ms, hz]: readonly [number, number]) => [ms, hz] as const;
  it("is the shortest one to any piece of it", () => {
    expect(distanceTo([[[0, 0], [100, 0]]], at, 50, 6)).toBe(6);
    expect(distanceTo([[[0, 0], [100, 100]]], at, 50, 50)).toBe(0);
    expect(distanceTo([[[0, 0], [100, 0]]], at, 103, 4)).toBe(5);
    expect(distanceTo([[[0, 0], [100, 0]]], at, 300, 0)).toBe(Infinity); // far away: not measured
    expect(distanceTo([], at, 0, 0)).toBe(Infinity);
  });

  it("is measured at right angles, and up to 20 to either side", () => {
    const line = [[[10, 20], [40, 60], [90, 60]]] as const;
    expect(distanceTo(line, at, 33, 34)).toBeCloseTo(10); // 10 beside the middle of the first piece
    expect(distanceTo(line, at, 70, 53)).toBeCloseTo(7);
    expect([-11, -10, 110, 111].map((x) => distanceTo(line, at, x, x < 0 ? 20 : 60))).toEqual([Infinity, 20, 20, Infinity]);
  });
});
