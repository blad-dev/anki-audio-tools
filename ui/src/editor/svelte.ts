// The part of our page script for Anki's new editor (SPEC C39), where the page has the note, and Python knows only its id.
//
// It tells Python which note the page shows and what is in its fields, and puts our edits into them. What Anki's page
// offers for that: getNoteInfo, setFields and saveNow. It has no event for a new note in the Add window, so we look.

export interface NoteInfo {
  id: string;
  mid: string;
  fields: string[];
}

interface AnkiPage {
  getNoteInfo(): NoteInfo;
  setFields(names: string[], values: string[]): void;
  saveNow(): Promise<void>;
  loadNote?(...args: unknown[]): Promise<void>;
}

export const LOOK_MS = 250;
// After each save Anki's page reads the note anew. One that it began before our change brings the old text back.
export const RELOAD_MS = 150;
const TRIES = 3;
const NEW = "0"; // the id of a note that is not added yet

export class NotePage {
  private shown: NoteInfo | null = null;
  private said: string[] = [];
  private load = 0;
  private writes = 0;
  private last: Promise<void> = Promise.resolve();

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
    if (!other && answers === undefined && now.fields.every((text, ord) => text === this.said[ord])) return;
    this.shown = now;
    this.said = [...now.fields];
    if (other) this.load += 1;
    const { load, writes } = this;
    this.send({ cmd: "note", load, writes, id: now.id, mid: now.mid, fields: this.said, ...(answers === undefined ? {} : { answers }) });
  }

  /** Python's ``answers``th question what the fields have now; ``typed``: with what the user has just typed. */
  ask(answers: number, typed: boolean): void {
    this.next(async () => {
      if (typed) await this.anki.saveNow();
      this.look(answers);
    });
  }

  /** Our ``writes``th change, made for the note that was Python's ``load``th. */
  write(writes: number, load: number, names: string[], values: string[]): void {
    this.next(async () => {
      this.look();
      this.writes = writes;
      if (load !== this.load) return; // the user has gone on to another note
      const before = this.said;
      for (let tries = 0; tries < TRIES; tries += 1) {
        this.anki.setFields(names, values);
        await this.anki.saveNow();
        this.said = [...values];
        this.look(); // Anki may store it a little differently
        await new Promise((done) => setTimeout(done, RELOAD_MS));
        this.look();
        if (load !== this.load || !this.said.some((text, ord) => text === before[ord] && text !== values[ord])) return;
      }
    });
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
      await load(...args);
      notes.look();
    };
  }
  notes.look();
  setInterval(() => document.hidden || notes.look(), LOOK_MS);
}

const { pycmd } = window as unknown as { pycmd?: (message: string) => void };
if (pycmd) start(window as unknown as AnkiPage, (message) => pycmd(`snappy:${JSON.stringify(message)}`));
