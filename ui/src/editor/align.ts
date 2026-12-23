// Where a recording goes on the clip's timeline (SPEC C23): its voice starts where the clip's does.
export type Runs = ReadonlyArray<ReadonlyArray<readonly [number, number]>>; // [ms, hz], a run of voiced frames each

const VOICE_MS = 60; // what is shorter is a click or a noise that sounds like a pitch

/** Where the voice is first heard at or after ``fromMs``; null if there is none. */
function voiceStart(runs: Runs, fromMs: number): number | null {
  const run = runs.find((points) => points[points.length - 1][0] - Math.max(points[0][0], fromMs) >= VOICE_MS);
  return run ? Math.max(run[0][0], fromMs) : null;
}

/** When the take starts on the clip's timeline: ``cursorMs``, where the user began it, if one of them has no voice. */
export function alignedStart(clip: Runs, take: Runs, cursorMs: number): number {
  const wanted = voiceStart(clip, cursorMs);
  const spoken = voiceStart(take, 0);
  return wanted === null || spoken === null ? cursorMs : wanted - spoken;
}

/** ``startMs`` so that some of the take's voice stays on a timeline of ``durationMs``. */
export function clampedStart(startMs: number, take: Runs, durationMs: number): number {
  if (!take.length) return startMs;
  const last = take[take.length - 1];
  return Math.round(Math.max(VOICE_MS - last[last.length - 1][0], Math.min(startMs, durationMs - VOICE_MS - take[0][0][0])));
}

/** How far ``x``, ``y`` is from the lines through ``runs``, whose points ``at`` puts on the plot. */
export function distanceTo(runs: Runs, at: (point: readonly [number, number]) => readonly [number, number], x: number, y: number): number {
  let least = Infinity;
  for (const run of runs) {
    let [fromX, fromY] = at(run[0]);
    for (const point of run) {
      const [toX, toY] = at(point);
      if (toX >= x - 20 && fromX <= x + 20) {
        const [wide, high] = [toX - fromX, toY - fromY];
        const along = Math.max(0, Math.min(1, ((x - fromX) * wide + (y - fromY) * high) / (wide * wide + high * high || 1)));
        least = Math.min(least, Math.hypot(x - fromX - along * wide, y - fromY - along * high));
      }
      [fromX, fromY] = [toX, toY];
    }
  }
  return least;
}
