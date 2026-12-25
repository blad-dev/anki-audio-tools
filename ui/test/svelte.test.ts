// Our script in Anki's new editor (SPEC C39), with a stand-in for what Anki's page offers.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LOOK_MS, NotePage, RELOAD_MS, type NoteInfo, start } from "../src/editor/svelte";

type Said = { load: number; typed?: boolean; writes: number; id: string; fields: string[]; answers?: number };

/** Anki's page: like it, it stores a change 600 ms later, or on saveNow. */
class Page {
  note: NoteInfo | null = { id: "7", mid: "1", fields: ["[sound:a.mp3]", "back"] };
  typed = new Map<number, string>();
  __snappyN?: NotePage;

  getNoteInfo(): NoteInfo {
    if (!this.note) throw new TypeError("no note");
    return { ...this.note };
  }

  setFields(_names: string[], values: string[]): void {
    values.forEach((text, ord) => {
      if (text !== this.note?.fields[ord]) this.typed.set(ord, text);
    });
  }

  async saveNow(): Promise<void> {
    await Promise.resolve();
    for (const [ord, text] of this.typed) if (this.note) this.note.fields[ord] = text;
    this.typed.clear();
  }
}

let page: Page;
let said: Said[];
let notes: NotePage;
const settled = () => vi.advanceTimersByTimeAsync(RELOAD_MS * 4);

beforeEach(() => {
  vi.useFakeTimers();
  page = new Page();
  said = [];
  notes = new NotePage(page, (message) => said.push(message as Said));
});

afterEach(() => vi.useRealTimers());

describe("what Python is told", () => {
  it("nothing before there is a note, then the note, once", () => {
    const { note } = page;
    page.note = null;
    notes.look();
    expect(said).toEqual([]);
    page.note = note;
    notes.look();
    notes.look();
    expect(said).toEqual([{ cmd: "note", load: 1, writes: 0, id: "7", mid: "1", fields: ["[sound:a.mp3]", "back"] }]);
  });

  it("whether the user typed into this note: Anki's page changes fields by itself, too", () => {
    notes.look();
    page.note!.fields = ["", "back"];
    notes.look();
    notes.typed();
    page.note!.fields = ["a", "back"];
    notes.look();
    page.note = { id: "8", mid: "2", fields: ["", ""] };
    notes.look();
    expect(said.map(({ typed }) => typed)).toEqual([undefined, undefined, true, undefined]);
  });

  it("a changed field belongs to the same note, also when Anki has read it anew", () => {
    notes.look();
    page.note!.fields[1] = "Rückseite";
    notes.look();
    page.note = { id: "7", mid: "1", fields: ["", "Rückseite"] };
    notes.look();
    expect(said.map(({ load, fields }) => [load, ...fields])).toEqual([
      [1, "[sound:a.mp3]", "back"],
      [1, "[sound:a.mp3]", "Rückseite"],
      [1, "", "Rückseite"],
    ]);
  });

  it("a field too many, left over from the note before, is corrected", () => {
    page.note = { id: "8", mid: "2", fields: ["[sound:b.mp3]", "back", "left over"] };
    notes.look();
    page.note = { id: "8", mid: "2", fields: ["[sound:b.mp3]", "back"] };
    notes.look();
    expect(said.map(({ load, fields }) => [load, fields.length])).toEqual([[1, 3], [1, 2]]);
  });

  it("the next note in the Add window is another one, although neither has an id", () => {
    page.note = { id: "0", mid: "1", fields: ["", ""] };
    notes.look();
    page.note.fields[0] = "[sound:b.mp3]";
    notes.look();
    page.note = { id: "0", mid: "1", fields: ["", ""] };
    notes.look();
    expect(said.map(({ load }) => load)).toEqual([1, 1, 2]);
  });

  it("an answer comes also when nothing changed, and with what was just typed if asked for", async () => {
    notes.look();
    page.typed.set(1, "typed");
    notes.ask(3, false);
    notes.ask(4, true);
    await settled();
    expect(said.slice(1).map(({ answers, fields }) => [answers, fields[1]])).toEqual([
      [3, "back"],
      [4, "typed"],
    ]);
  });
});

describe("our change", () => {
  it("is stored at once and does not come back as the user's", async () => {
    notes.look();
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    notes.look();
    expect(page.note?.fields).toEqual(["[sound:b.mp3]", "back"]);
    expect(said.slice(1)).toEqual([{ cmd: "note", load: 1, writes: 1, id: "7", mid: "1", fields: ["[sound:b.mp3]", "back"] }]);
  });

  it("is put in again when Anki's page was just reading the note as it was before", async () => {
    notes.look();
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await vi.advanceTimersByTimeAsync(RELOAD_MS / 2);
    page.note = { id: "7", mid: "1", fields: ["[sound:a.mp3]", "back"] };
    await settled();
    expect(page.note.fields).toEqual(["[sound:b.mp3]", "back"]);
  });

  it("does not look like the user's change while Anki's page shows the note as it was before", async () => {
    const { saveNow } = page;
    let late = 2;
    page.saveNow = async () => {
      await saveNow.call(page);
      if (late > 0) page.note = { id: "7", mid: "1", fields: ["[sound:a.mp3]", "back"] };
      late -= 1;
    };
    start(page, (message) => said.push(message as Said));
    page.__snappyN!.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    for (let ms = 0; ms < 3 * LOOK_MS; ms += 10) {
      await vi.advanceTimersByTimeAsync(10);
      page.__snappyN!.look(); // as when Anki has loaded it
    }
    expect(said.map(({ writes, fields }) => [writes, fields[0]])).toEqual([[0, "[sound:a.mp3]"], [1, "[sound:b.mp3]"]]);
  });

  it("that Anki takes back again and again is told as it is in the end", async () => {
    notes.look();
    page.saveNow = async () => void (page.note = { id: "7", mid: "1", fields: ["[sound:a.mp3]", "back"] });
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    expect(said[said.length - 1]).toMatchObject({ writes: 1, fields: ["[sound:a.mp3]", "back"] });
  });

  it("does not take away what the user does to the field afterwards", async () => {
    notes.look();
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await vi.advanceTimersByTimeAsync(RELOAD_MS / 2);
    page.note!.fields[0] = "";
    await settled();
    expect(page.note?.fields).toEqual(["", "back"]);
  });

  it("does not reach another note that the user has gone on to", async () => {
    notes.look();
    page.note = { id: "8", mid: "1", fields: ["[sound:c.mp3]", ""] };
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    expect(page.note.fields).toEqual(["[sound:c.mp3]", ""]);
    expect(said[said.length - 1]).toMatchObject({ load: 2, id: "8" });
  });

  it("leaves what the user typed into another field since, and tells Python of it", async () => {
    notes.look();
    page.typed.set(1, "typed");
    notes.typed();
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    expect(page.note?.fields).toEqual(["[sound:b.mp3]", "typed"]);
    expect(said[said.length - 1]).toMatchObject({ writes: 1, fields: ["[sound:b.mp3]", "typed"] });
  });

  it("reaches Python with what was typed just before, whose own message Python took for an old one", async () => {
    notes.look();
    page.note!.fields[1] = "typed";
    notes.look(); // on its way while Python sends its first change: it says 0 changes, and Python has made 1
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    expect(said.filter(({ writes }) => writes === 1).pop()?.fields).toEqual(["[sound:b.mp3]", "typed"]);
  });

  it("is not taken back by a look at the page while Anki still stores it", async () => {
    const store = page.saveNow.bind(page);
    page.saveNow = () => {
      notes.look();
      return store();
    };
    notes.look();
    notes.write(1, 1, ["Front", "Back"], { 0: "[sound:b.mp3]" });
    await settled();
    expect(new Set(said.slice(1).map(({ fields }) => fields[0]))).toEqual(new Set(["[sound:b.mp3]"]));
  });

  it("that fails does not keep the next one from the page", async () => {
    notes.look();
    const right = page.setFields;
    page.setFields = () => {
      throw new Error("no");
    };
    notes.write(1, 1, ["Front", "Back"], { 0: "x" });
    await vi.advanceTimersByTimeAsync(0).catch(() => undefined);
    page.setFields = right;
    notes.write(2, 1, ["Front", "Back"], { 0: "y" });
    await settled();
    expect(page.note?.fields[0]).toBe("y");
  });
});

it("looks when Anki has loaded a note, and every quarter of a second", async () => {
  const loading = Object.assign(page, { loadNote: async () => void (page.note = { id: "9", mid: "1", fields: ["", ""] }) });
  start(loading, (message) => said.push(message as Said));
  await loading.loadNote();
  expect(said.map(({ id }) => id)).toEqual(["7", "9"]);
  page.note!.fields[0] = "x";
  await vi.advanceTimersByTimeAsync(LOOK_MS);
  expect(said).toHaveLength(3);
});
