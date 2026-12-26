// The part of our page script for Anki's new editor (SPEC C39), where the page has the note, and Python knows only its id.
//
// It tells Python which note the page shows and what is in its fields, and puts our edits into them. What Anki's page
// offers for that: getNoteInfo, setFields, saveNow and reloadNote. It has no event for a new note in the Add window, so we look.
import { keepCaret } from "./caret-keeper";

export interface NoteInfo {
  id: string;
  mid: string;
  fields: string[];
}

interface AnkiPage {
  getNoteInfo(): NoteInfo;
  setFields(names: string[], values: string[]): void;
  saveNow(...args: unknown[]): Promise<void>;
  reloadNote(): Promise<void>;
  loadNote?(...args: unknown[]): Promise<void>;
}

export const LOOK_MS = 250;
const HOLD_MS = 3000; // no longer: a save that never ends must not keep the keys
export const CALM_MS = 400; // so long without a key, and the user has stopped typing
export const SETTLE_MS = 150; // in the Add window, whose note Anki's page cannot read anew
const TRIES = 5;
// What the keys do to a text: the page can hold these back and do them later.
const KEYS: Record<string, string> = {
  insertText: "insertText",
  insertParagraph: "insertParagraph",
  insertLineBreak: "insertLineBreak",
  deleteContentBackward: "delete",
  deleteContentForward: "forwardDelete",
};
const MOVES: Record<string, [direction: "backward" | "forward", by: string]> = {
  ArrowLeft: ["backward", "character"],
  ArrowRight: ["forward", "character"],
  ArrowUp: ["backward", "line"],
  ArrowDown: ["forward", "line"],
  Home: ["backward", "lineboundary"],
  End: ["forward", "lineboundary"],
};

/** ``now``, which the user has typed into since it was ``before``, with the change from ``before`` to ``after``: a sound's
 * tag, or what was added. Null when the user has taken away what it changes. */
export function rebased(before: string, after: string, now: string): string | null {
  if (now === before) return after;
  if (after.startsWith(before)) return now + after.slice(before.length);
  let start = 0;
  while (start < before.length && before[start] === after[start]) start += 1;
  let end = before.length;
  let to = after.length;
  while (end > start && to > start && before[end - 1] === after[to - 1]) {
    end -= 1;
    to -= 1;
  }
  // Whole tags: from the one where the change begins to the end of the one where it ends.
  start = Math.max(0, before.lastIndexOf("[sound:", start));
  const open = before.lastIndexOf("[sound:", end) > before.lastIndexOf("]", end - 1) ? before.indexOf("]", end) + 1 : 0;
  if (open) {
    to += open - end;
    end = open;
  }
  const old = before.slice(start, end);
  const place = before.slice(0, start).split(old).length; // the same sound can be there twice
  const parts = old ? now.split(old) : [now];
  if (parts.length < 2) return null;
  const at = Math.min(place, parts.length - 1);
  return parts.slice(0, at).join(old) + after.slice(start, to) + parts.slice(at).join(old);
}
const NEW = "0"; // the id of a note that is not added yet

export class NotePage {
  private shown: NoteInfo | null = null;
  private said: string[] = [];
  private load = 0;
  private writes = 0;
  private unsaved = false; // the user has typed since Anki's page last stored something for us
  private touched = false; // the user has typed into this note
  private typedAt = -Infinity;
  private held: (() => void)[] | null = null; // what the keys pressed while the page exchanges the note will do
  private saving = false; // it is we who call saveNow
  private late: ((fields: string[]) => boolean) | null = null; // Anki has put back what was there before our change
  private last: Promise<void> = Promise.resolve();
  loading: Promise<void> | null = null; // Anki has asked for a note, perhaps the next one, and the page is reading it

  constructor(
    private readonly anki: AnkiPage,
    private readonly send: (message: object) => void,
  ) {}

  /** Tell Python about another note, or about fields that changed. */
  look(answers?: number): void {
    let now: NoteInfo;
    try {
      now = this.anki.getNoteInfo();
    } catch {
      return; // no note yet
    }
    const before = this.shown;
    // Anki changes the fields of a note in place; the next note in the Add window, which has the same id, brings its own.
    const other = !before || before.id !== now.id || before.mid !== now.mid || (now.id === NEW && before.fields !== now.fields);
    if (!other && this.late?.(now.fields)) return; // we change it again
    const same = now.fields.length === this.said.length && now.fields.every((text, ord) => text === this.said[ord]);
    if (!other && answers === undefined && same) return;
    this.shown = now;
    this.said = [...now.fields];
    if (other) {
      this.load += 1;
      this.touched = false;
    }
    const { load, writes } = this;
    this.send({ cmd: "note", load, writes, id: now.id, mid: now.mid, fields: this.said, ...(this.touched ? { typed: true } : {}), ...(answers === undefined ? {} : { answers }) });
  }

  /** Python's ``answers``th question what the fields have now; ``typed``: with what the user has just typed. */
  ask(answers: number, typed: boolean): void {
    this.next(async () => {
      if (!typed) return this.look(answers);
      await this.holding(async () => {
        await this.save();
        this.look(answers);
        await this.settle(this.load);
      });
    });
  }

  typed(): void {
    this.unsaved = this.touched = true;
    this.typedAt = performance.now();
  }

  /** After each save Anki's page reads the note anew, over what was typed meanwhile. So the keys pressed during
   * ``work``, which saves, take effect after it. */
  private async holding(work: () => Promise<void>): Promise<void> {
    this.held = [];
    const caret = keepCaret();
    const limit = setTimeout(() => this.release(), HOLD_MS);
    try {
      await work();
    } finally {
      clearTimeout(limit);
      caret();
      this.release();
    }
  }

  /** What was held takes effect, and the keys are free. */
  private release(): void {
    const { held } = this;
    this.held = null;
    held?.forEach((key) => key());
  }

  /** Anki saves by itself, before it goes on to another note or closes: with what was held. */
  leaving(): void {
    if (!this.saving) this.release();
  }

  /** Until the user pauses: what an input method composes cannot be held back. */
  private async calm(): Promise<void> {
    for (let left; (left = this.typedAt + CALM_MS - performance.now()) > 0; ) await new Promise((done) => setTimeout(done, left));
  }

  /** What was typed until now goes first. */
  private before(): void {
    this.held?.splice(0).forEach((key) => key());
  }

  private hold(event: Event, key: () => void): void {
    event.preventDefault();
    event.stopImmediatePropagation();
    this.held!.push(key);
  }

  input(event: InputEvent): void {
    const command = KEYS[event.inputType];
    if (!this.held || event.isComposing || !event.cancelable) return;
    if (command) this.hold(event, () => document.execCommand(command, false, event.data ?? ""));
    else this.before(); // a paste, for one, comes after what was typed before it
  }

  /** A click, or a key that types nothing: also after what was typed before it. */
  other(event: Event): void {
    if (!this.held) return;
    const { key = "", ctrlKey, metaKey, altKey, shiftKey, isComposing } = event as KeyboardEvent;
    const command = ctrlKey || metaKey || altKey;
    if (isComposing || (key.length === 1 && !command) || /^(Shift|Control|Alt|Meta|CapsLock|Dead|Process|Unidentified)/.test(key)) return;
    const [target] = event.composedPath();
    const move = MOVES[key];
    const edits = /^(Enter|Backspace|Delete)$/.test(key);
    if (command || (!move && !edits)) return this.before();
    if ((target as HTMLElement).closest(".CodeMirror")) {
      // The HTML view acts on the key itself, not on what it would do to a text.
      const again = new KeyboardEvent(event.type, event as KeyboardEvent);
      return this.hold(event, () => target.dispatchEvent(again));
    }
    if (!(target as HTMLElement).isContentEditable) return this.before();
    if (!move) return; // input() is asked next
    const root = (target as Node).getRootNode() as Document;
    this.hold(event, () => (root.getSelection?.() ?? document.getSelection())?.modify(shiftKey ? "extend" : "move", ...move));
  }

  /** Our ``writes``th change, made for the note that was Python's ``load``th: ``changes`` by the fields' positions, and
   * ``texts``, what Python had there before and after, for a field that the user has typed into since. */
  write(writes: number, load: number, names: string[], changes: Record<number, string>, texts: Record<number, [string, string]> = {}): void {
    this.next(() => this.calm().then(() => this.holding(async () => {
      if (this.unsaved) await this.save(); // setFields takes all fields
      this.look();
      this.writes = writes;
      if (load !== this.load) return; // the user has gone on to another note
      const known = this.said;
      if (this.touched)
        for (const [ord, [before, after]] of Object.entries(texts)) {
          const now = known[Number(ord)];
          if (now !== before) changes[Number(ord)] = rebased(before, after, now) ?? now;
        }
      const changed = (fields: string[]) => fields.map((text, ord) => changes[ord] ?? text);
      const late = (fields: string[]) => fields.some((text, ord) => text === known[ord] && text !== (changes[ord] ?? text));
      try {
        for (let left = TRIES; left > 0; left -= 1) {
          this.late = left > 1 ? late : null;
          this.anki.setFields(names, changed(this.anki.getNoteInfo().fields));
          await this.store();
          this.said = []; // tell it anyway: what the user typed just before our change, Python took for old
          this.look(); // Anki may store it a little differently, and the user may have typed elsewhere
          await this.settle(load);
          this.look();
          if (load !== this.load || !late(this.anki.getNoteInfo().fields)) return;
        }
      } finally {
        this.late = null;
      }
    })));
  }

  /** Until the page has what Anki has stored. After each save the page reads the note anew, and a slow machine is still at
   * it when the next change comes: the text from before that change then takes its place, even in the middle of its save,
   * which stores nothing. A new reading ends all that are on their way. */
  private async settle(load: number): Promise<void> {
    if (this.shown?.id === NEW) return new Promise((done) => setTimeout(done, SETTLE_MS));
    if (this.unsaved) await this.save(); // what the user typed meanwhile
    if (load !== this.load) return;
    try {
      await (this.loading ?? this.anki.reloadNote());
    } catch {
      // Anki has begun one after ours
    }
  }

  private save(): Promise<void> {
    this.unsaved = false;
    return this.store();
  }

  private store(): Promise<void> {
    this.saving = true;
    try {
      return this.anki.saveNow();
    } finally {
      this.saving = false;
    }
  }

  private next(work: () => Promise<void>): void {
    this.last = this.last.then(work).catch((error: unknown) => {
      setTimeout(() => {
        throw error; // into the log
      });
    });
  }
}

export function start(page: AnkiPage & { __snappyN?: NotePage }, send: (message: object) => void): void {
  const notes = (page.__snappyN = new NotePage(page, send));
  const load = page.loadNote;
  if (load) {
    page.loadNote = async (...args) => {
      const loading = (notes.loading = load(...args));
      try {
        await loading;
      } finally {
        if (notes.loading === loading) notes.loading = null;
      }
      notes.look();
    };
  }
  const save = page.saveNow;
  page.saveNow = (...args) => {
    notes.leaving();
    return save.apply(page, args);
  };
  notes.look();
  document.addEventListener("input", () => notes.typed(), true);
  document.addEventListener("beforeinput", (event) => notes.input(event), true);
  for (const type of ["keydown", "pointerdown"]) document.addEventListener(type, (event) => notes.other(event), true);
  setInterval(() => document.hidden || notes.look(), LOOK_MS);
}

const { pycmd } = window as unknown as { pycmd?: (message: string) => void };
if (pycmd) start(window as unknown as AnkiPage, (message) => pycmd(`snappy:${JSON.stringify(message)}`));
