// How close the melody of a recording is to the clip's (SPEC C35).
import { describe, expect, it } from "vitest";

import type { Runs } from "../src/editor/align";
import { closeness } from "../src/editor/closeness";

declare const process: { env: Record<string, string | undefined> };

type Points = Array<[number, number]>;
/** A run of voice from ``from``, ``ms`` long, whose pitch in semitones over 100 Hz is ``melody`` of the share passed. */
const run = (from: number, ms: number, melody: (share: number) => number): Points =>
  Array.from({ length: Math.floor(ms / 10) + 1 }, (_, step) => [from + step * 10, 100 * 2 ** (melody((step * 10) / ms) / 12)]);
const falls = (share: number) => 6 - 6 * share;
const rises = (share: number) => 6 * share;
const bends = (share: number) => 4 * Math.sin(share * 6);
const clip: Runs = [run(200, 400, falls), run(700, 500, bends)];
const shifted = (runs: Runs, by: number, higher = 0, slower = 1): Runs => runs.map((each) => each.map(([ms, hz]) => [ms * slower + by, hz * 2 ** (higher / 12)] as const));

describe("The closeness of two melodies", () => {
  it("is 100 for the same one, however high the voice is", () => {
    expect(closeness(clip, shifted(clip, -200), 200)).toBe(100);
    expect(closeness(clip, shifted(clip, -200, 12), 200)).toBe(100);
    expect(closeness(clip, shifted(clip, -200, -7), 200)).toBe(100);
  });

  it("stays high for a slower voice or a slightly wrong place", () => {
    expect(closeness(clip, shifted(clip, -260, 0, 1.3), 200)).toBeGreaterThan(80);
    expect(closeness(clip, shifted(clip, -200), 260)).toBeGreaterThan(80);
  });

  it("falls the more the melody differs", () => {
    const half = closeness(clip, [run(0, 400, (share) => 3 - 3 * share), run(500, 500, (share) => bends(share) / 2)], 200)!;
    const flat = closeness(clip, [run(0, 400, () => 3), run(500, 500, () => 0)], 200)!;
    const other = closeness(clip, [run(0, 400, rises), run(500, 500, (share) => -bends(share))], 200)!;
    expect(half).toBeLessThan(90);
    expect(flat).toBeLessThan(half);
    expect(other).toBeLessThan(50);
  });

  it("compares only the start when only that was repeated, but the whole of a selected part", () => {
    const start = [run(0, 400, falls)];
    expect(closeness(clip, start, 200)).toBeGreaterThan(95);
    expect(closeness(clip, start, 200, 1200)).toBeLessThan(75);
    expect(closeness(clip, start, 200, 620)).toBeGreaterThan(95);
  });

  it("passes over a creak that the analysis hears an octave lower", () => {
    expect(closeness(clip, creak, 200)).toBeGreaterThan(85);
  });

  // The scores as they were tuned with real recordings (SPEC C35): a change of the calculation shows here.
  const words: Runs = [run(100, 300, rises), run(450, 250, falls), run(720, 200, bends), run(1100, 400, falls), run(1700, 600, bends)];
  const coarse = (runs: Runs): Runs => runs.map((each) => each.filter((_, index) => index % 7 === 0));
  const tunes = [rises, falls, bends, falls, rises, bends, falls, rises];
  const many: Runs = tunes.map((tune, index) => run(100 + index * 400, 180 + 20 * (index % 3), tune));
  const creak = shifted(clip, -200).map((each) => each.map(([ms, hz]) => [ms, ms > 960 ? hz / 4 : hz] as const));
  it.each<[string, number | null, Runs, Runs, number, number?]>([
    ["silence before the voice", 95, clip, shifted(clip, 150, 0, 1.3), -210],
    ["silence before it, beside a selected part", 100, words, shifted(words.slice(3), 300), -300, 2300],
    ["the first six of eight words", 93, many, shifted(many.slice(0, 6), -100, 2, 1.1), 100],
    ["words from the middle on", 90, many, shifted(many.slice(2, 5), -800, 0, 0.9), 900],
    ["all eight words, twice as slow", 90, many, shifted(many, -200, 0, 2), 100],
    ["one short word, where all are longer", 84, [run(0, 1500, bends), run(1700, 900, falls)], [run(0, 240, bends)], 0],
    ["a selected part with hardly any voice", null, [run(0, 100, bends), run(300, 900, falls)], [run(0, 240, bends)], 0, 290],
    ["a voice twice as fast", 61, clip, shifted(clip, -100, 0, 0.5), 200],
    ["one far longer than the clip", 61, [run(0, 300, rises), run(400, 300, falls)], [run(0, 3000, bends)], 0],
    ["a single voiced frame between the words", 99, words, [...shifted(words.slice(0, 3), -100), [[900, 130]], ...shifted(words.slice(3), -100)], 100],
    ["few measured points", 95, coarse(words), shifted(coarse(words), -130, 0, 1.15), 100],
    ["a creak at the end", 97, clip, creak, 200],
    ["a word that begins before the part", 92, words, [run(0, 260, falls)], 1240, 1500],
    ["a slower voice", 95, clip, shifted(clip, -260, 0, 1.3), 200],
    ["a faster, higher one", 93, clip, shifted(clip, -140, 3, 0.7), 200],
    ["one placed too late", 100, clip, shifted(clip, -200), 320],
    ["one placed too early", 100, clip, shifted(clip, -200), 60],
    ["half the melody", 70, clip, [run(0, 400, (share) => 3 - 3 * share), run(500, 500, (share) => bends(share) / 2)], 200],
    ["none at all", 40, clip, [run(0, 400, () => 3), run(500, 500, () => 0)], 200],
    ["the opposite one", 39, clip, [run(0, 400, rises), run(500, 500, (share) => -bends(share))], 200],
    ["no pause between the words", 64, clip, [run(0, 1000, falls)], 200],
    ["the first two words", 76, words, [run(0, 320, rises), run(360, 260, falls)], 100],
    ["three words", 83, words, [run(0, 280, rises), run(330, 270, bends), run(700, 180, falls)], 100],
    ["the last two words", 97, words, [run(0, 420, falls), run(640, 580, bends)], 1100],
    ["another word than the selected one", 6, words, [run(0, 380, rises)], 1100, 1500],
    ["a whole word for half a selected one", 74, words, [run(0, 200, falls)], 1100, 1300],
    ["a long recording", 88, [run(0, 14000, (share) => 5 * Math.sin(share * 40))], [run(0, 15000, (share) => 4 * Math.sin(share * 41))], 0],
  ])("%s: %s %%", (_name, score, speaker, take, startMs, untilMs) => {
    expect(closeness(speaker, take, startMs, untilMs)).toBe(score);
  });

  it("is the same a minute later, and after a silence in the recording", () => {
    const takes: Runs[] = [[run(0, 320, rises), run(360, 260, falls)], [run(0, 280, rises), run(330, 270, bends), run(700, 180, falls)], shifted(words, -100, 0, 1.6), [run(0, 9000, bends)]];
    for (const take of takes) {
      const score = closeness(words, take, 100);
      expect(closeness(shifted(words, 60_000), take, 60_100)).toBe(score);
      expect(closeness(words, shifted(take, 2000), -1900)).toBe(score);
    }
  });

  it("knows a selected part that ends in the shortest of pauses", () => {
    expect(closeness([run(200, 400, falls), run(630, 500, bends)], [run(0, 400, falls)], 200, 615)).toBe(100);
  });

  it("is none without enough voice in both", () => {
    expect(closeness(clip, [], 0)).toBeNull();
    expect(closeness(clip, [run(0, 50, falls)], 200)).toBeNull();
    expect(closeness([], clip, 0)).toBeNull();
    expect(closeness(clip, clip, 5000)).toBeNull();
  });

  it.skipIf(process.env.MUTANTS)("takes no time to notice, even for two minutes", () => {
    const long = Array.from({ length: 60 }, (_, index) => run(index * 2000, 1500, index % 2 ? bends : falls));
    const times = Array.from({ length: 5 }, () => {
      const start = performance.now();
      expect(closeness(long, long, 0)).toBeGreaterThan(90);
      return performance.now() - start;
    });
    expect(Math.min(...times)).toBeLessThan(500); // the fastest: a machine that others use, too, stops now and then
  });
});
