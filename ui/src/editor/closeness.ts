// How close the melody of a recording is to the clip's (SPEC C35). Only the ups and downs count: how high the voice is,
// and how fast it speaks, do not.
import type { Runs } from "./align";

const FRAME_MS = 20;
const MOST_FRAMES = 500; // a longer recording gets longer frames: the time grows with their number squared
const MOST_ENDS = 5;
const JUMP = 9; // semitones from the voice's middle: a creak, or the analysis an octave off
const CHANCE = 0.3; // what melodies that have nothing to do with each other still share
const LEAST = 8; // voiced frames: less is no melody
const PAUSE_MS = 60; // a gap this long can be a word's end
const EARLY_MS = 200; // the voice may have started this long before the recording's place
const FLAT = 1; // semitones: what differs in a voice that hardly moves
const BENT = 0.15; // of a step's cost: a step of one voice alone, so that stretching is not free
type Line = Array<number | null>; // semitones by frame; null: no voice

/** ``runs`` between ``fromMs`` and ``toMs``, a value every ``frameMs`` from the first voiced frame to the last. */
function lineOf(runs: Runs, frameMs: number, fromMs = -Infinity, toMs = Infinity): Line {
  const line: Line = [];
  let origin = -1;
  for (const run of runs) {
    let at = 0;
    const [first, last] = [Math.max(run[0][0], fromMs), Math.min(run[run.length - 1][0], toMs)];
    if (first > last) continue;
    if (origin < 0) origin = Math.ceil(first / frameMs);
    for (let frame = Math.ceil(first / frameMs); frame * frameMs <= last; frame += 1) {
      const ms = frame * frameMs;
      while (at < run.length - 2 && run[at + 1][0] < ms) at += 1;
      const [[left, low], [right, high]] = [run[at], run[Math.min(at + 1, run.length - 1)]];
      const share = right > left ? Math.max(0, Math.min(1, (ms - left) / (right - left))) : 0;
      while (line.length < frame - origin) line.push(null);
      line[frame - origin] = 12 * Math.log2(low + share * (high - low));
    }
  }
  const middle = median(voiced(line));
  return line.map((each) => (each !== null && Math.abs(each - middle) > JUMP ? null : each));
}

const voiced = (line: Line): number[] => line.filter((each): each is number => each !== null);

function median(values: number[]): number {
  const sorted = values.slice().sort((a, b) => a - b);
  return sorted.length ? sorted[sorted.length >> 1] : 0;
}

function spread(line: Line): number {
  const values = voiced(line);
  const middle = median(values);
  return values.reduce((sum, each) => sum + Math.abs(each - middle), 0) / Math.max(1, values.length);
}

/** The least mean difference of the lines when one is stretched along the other, and by how much ``b`` is higher there. */
function along(a: Line, b: Line, higher: number, gap: number): { cost: number; higher: number } {
  const [rows, columns] = [a.length, b.length];
  const width = Math.max(10, Math.ceil(0.2 * Math.max(rows, columns)));
  const total = new Float64Array(rows * columns).fill(Infinity);
  const count = new Float64Array(rows * columns);
  const from = new Uint8Array(rows * columns);
  for (let i = 0; i < rows; i += 1) {
    const middle = (i * (columns - 1)) / Math.max(1, rows - 1);
    for (let j = Math.max(0, Math.floor(middle - width)); j <= Math.min(columns - 1, Math.ceil(middle + width)); j += 1) {
      const [x, y] = [a[i], b[j]];
      const silent = x === null && y === null;
      const cost = silent ? 0 : x === null || y === null ? gap : Math.min(2 * gap, Math.abs(y - x - higher));
      const cell = i * columns + j;
      const step = silent ? 0 : 1;
      if (cell === 0) {
        total[0] = cost;
        count[0] = step;
        continue;
      }
      const ways = [i && j ? cell - columns - 1 : -1, i ? cell - columns : -1, j ? cell - 1 : -1];
      ways.forEach((way, index) => {
        // Outside the matrix or the searched band it is NaN or Infinity, which is never less.
        const sum = total[way] + cost + (index ? BENT * gap * step : 0);
        if (sum < total[cell]) {
          total[cell] = sum;
          count[cell] = count[way] + step;
          from[cell] = index;
        }
      });
    }
  }
  const differences: number[] = [];
  for (let i = rows - 1, j = columns - 1; ; ) {
    const [x, y] = [a[i], b[j]];
    if (x !== null && y !== null) differences.push(y - x);
    const way = from[i * columns + j];
    if (!i && !j) break;
    if (way !== 2) i -= 1;
    if (way !== 1) j -= 1;
  }
  const last = rows * columns - 1;
  return { cost: total[last] / Math.max(1, count[last]), higher: median(differences) };
}

function compared(clip: Line, take: Line): number {
  const scale = spread(clip) + spread(take) + FLAT;
  let higher = median(voiced(take)) - median(voiced(clip));
  let least = Infinity;
  for (let round = 0; round < 3; round += 1) {
    const found = along(clip, take, higher, scale / 2);
    least = Math.min(least, found.cost);
    if (Math.abs(found.higher - higher) < 0.05) break;
    higher = found.higher;
  }
  return Math.max(0, (1 - least / scale - CHANCE) / (1 - CHANCE));
}

/**
 * From 0 to 100; null when one of them has too little voice. ``startMs``: where the take is on the clip's timeline.
 * ``untilMs``: the end of the part that was to be repeated. Without one the take is compared up to the end of a word
 * that fits its length best, as the user may have repeated only the start.
 */
export function closeness(clip: Runs, take: Runs, startMs: number, untilMs = Infinity): number | null {
  if (!take.length) return null;
  const lastRun = take[take.length - 1];
  const lengthMs = lastRun[lastRun.length - 1][0] - take[0][0][0];
  const frameMs = Math.max(FRAME_MS, lengthMs / MOST_FRAMES);
  const spoken = lineOf(take, frameMs);
  if (voiced(spoken).length < LEAST) return null;
  const fromMs = startMs + take[0][0][0] - EARLY_MS;
  const first = clip.find((run) => run[run.length - 1][0] >= fromMs + EARLY_MS / 2);
  if (!first) return null;
  const beginMs = Math.max(first[0][0], fromMs);
  const ends = clip
    .filter((run, index) => run[run.length - 1][0] > beginMs && run[0][0] < untilMs && (index === clip.length - 1 || clip[index + 1][0][0] - run[run.length - 1][0] >= PAUSE_MS || clip[index + 1][0][0] >= untilMs))
    .map((run) => Math.min(untilMs, run[run.length - 1][0]));
  const off = (end: number): number => Math.abs(end - beginMs - lengthMs);
  const nearest = ends.slice().sort((one, other) => off(one) - off(other));
  const fitting = nearest.filter((end) => end - beginMs > 0.6 * lengthMs && end - beginMs < 1.7 * lengthMs).slice(0, MOST_ENDS);
  const wanted = untilMs < Infinity ? ends.slice(-1) : fitting.length ? fitting : nearest.slice(0, 1);
  const scores = wanted
    .map((end) => lineOf(clip, Math.max(frameMs, (end - beginMs) / (2 * MOST_FRAMES)), beginMs, end)).filter((line) => voiced(line).length >= LEAST);
  return scores.length ? Math.round(100 * Math.max(...scores.map((line) => compared(line, spoken)))) : null;
}
