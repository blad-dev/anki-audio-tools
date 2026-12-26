// The part of our page script for Anki's new editor (SPEC C39), where the page has the note, and Python knows only its id.
//
// It tells Python which note the page shows and what is in its fields, and puts our edits into them. What Anki's page
// offers for that: getNoteInfo, setFields, saveNow and reloadNote. It has no event for a new note in the Add window, so we look.

export interface NoteInfo {
  id: string;
  mid: string;
  fields: string[];
}

interface AnkiPage {
  getNoteInfo(): NoteInfo;
  setFields(names: string[], values: string[]): void;
  saveNow(): Promise<void>;
  reloadNote(): Promise<void>;
  loadNote?(...args: unknown[]): Promise<void>;
}

export const LOOK_MS = 250;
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
const NEW = "0"; // the id of a note that is not added yet

export class NotePage {
  private shown: NoteInfo | null = null;
  private said: string[] = [];
  private load = 0;
  private writes = 0;
  private unsaved = false; // the user has typed since Anki's page last stored something for us
  private touched = false; // the user has typed into this note
  private typedAt = -Infinity;
  private held: [command: string, text: string][] | null = null; // the keys pressed while the page exchanges the note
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
    try {
      await work();
    } finally {
      const { held } = this;
      this.held = null;
      for (const [command, text] of held) document.execCommand(command, false, text);
    }
  }

  /** Until the user pauses: what an input method composes cannot be held back. */
  private async calm(): Promise<void> {
    for (let left; (left = this.typedAt + CALM_MS - performance.now()) > 0; ) await new Promise((done) => setTimeout(done, left));
  }

  key(event: InputEvent): void {
    const command = KEYS[event.inputType];
    if (!this.held || !command || event.isComposing || !event.cancelable) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    this.held.push([command, event.data ?? ""]);
  }

  /** Our ``writes``th change, made for the note that was Python's ``load``th: ``changes`` by the fields' positions. */
  write(writes: number, load: number, names: string[], changes: Record<number, string>): void {
    this.next(() => this.calm().then(() => this.holding(async () => {
      if (this.unsaved) await this.save(); // setFields takes all fields
      const known = this.said;
      this.look();
      this.writes = writes;
      if (load !== this.load) return; // the user has gone on to another note
      const changed = (fields: string[]) => fields.map((text, ord) => changes[ord] ?? text);
      const late = (fields: string[]) => fields.some((text, ord) => text === known[ord] && text !== (changes[ord] ?? text));
      try {
        for (let left = TRIES; left > 0; left -= 1) {
          this.late = left > 1 ? late : null;
          this.anki.setFields(names, changed(this.anki.getNoteInfo().fields));
          await this.anki.saveNow();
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
    return this.anki.saveNow();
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
  notes.look();
  document.addEventListener("input", () => notes.typed(), true);
  document.addEventListener("beforeinput", (event) => notes.key(event), true);
  setInterval(() => document.hidden || notes.look(), LOOK_MS);
}

const { pycmd } = window as unknown as { pycmd?: (message: string) => void };
if (pycmd) start(window as unknown as AnkiPage, (message) => pycmd(`snappy:${JSON.stringify(message)}`));
