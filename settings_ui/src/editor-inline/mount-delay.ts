/**
 * Decides when the controls of a newly loaded note are built.
 *
 * Building them takes longer than one key repeat. While someone skips through
 * notes, only the note that stays selected gets controls. A note that follows
 * after a break, and a reload of the same note, still gets them at once.
 */

/** A note that follows this soon after the previous one counts as skipping. */
const SKIPPING_MS = 150;
/** Longer than the default key repeat on macOS (90 ms), Linux and Windows (33 ms). */
const SETTLED_MS = 120;

let lastNoteId: number | null = null;
let lastActivityMs = Number.NEGATIVE_INFINITY;
let isSkipping = false;

export function mountDelayForNote(noteId: number | null): number {
  const now = performance.now();
  // Anki can load a note more than once; a repeated load does not change the decision for it.
  if (noteId !== lastNoteId) {
    isSkipping = noteId !== null && lastNoteId !== null && now - lastActivityMs < SKIPPING_MS;
  }
  lastNoteId = noteId;
  lastActivityMs = now;
  return isSkipping ? SETTLED_MS : 0;
}

/** Keeps the time that a slow computer needs for building out of the break between two notes. */
export function recordControlsMounted(): void {
  isSkipping = false;
  lastActivityMs = performance.now();
}
