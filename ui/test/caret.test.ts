// The input with the caret shows an edit's new file, which Anki leaves out there (its next key would save the old one).
import { beforeEach, describe, expect, it } from "vitest";

import { showSounds } from "../src/editor/caret";

let container: HTMLElement;

beforeEach(() => {
  document.body.innerHTML = '<div class="field-container"><div class="rich-text-editable" tabindex="0"></div></div><input>';
  container = document.querySelector<HTMLElement>(".field-container")!;
});

describe("the rich text", () => {
  /** The text of the field after ``html`` came, which showed ``before``. */
  function shown(before: string, html: string, focus = true): string {
    const host = container.querySelector<HTMLElement>(".rich-text-editable")!;
    const root = host.shadowRoot ?? host.attachShadow({ mode: "open" });
    root.innerHTML = `<anki-editable>${before}</anki-editable>`;
    (focus ? host : document.querySelector("input")!).focus();
    showSounds(container, html);
    return root.querySelector("anki-editable")!.innerHTML;
  }

  it("gets the new names, and keeps what was typed since", () => {
    expect(shown("one [sound:a.mp3]<b>typed</b> [sound:b.mp3] [sound:c.mp3]", "one [sound:a2.mp3] [sound:b.mp3] [sound:c-longer.mp3]")).toBe(
      "one [sound:a2.mp3]<b>typed</b> [sound:b.mp3] [sound:c-longer.mp3]",
    );
  });

  it("keeps the text behind a sound that has a link to a sound in brackets", () => {
    for (const other of ["cat.wav", "clip.mp4"]) {
      const text = (name: string) => `[sound:${name}] [source: https://x.org/cat.wav] meaning`;
      expect(shown(`${text(other)} typed`, text("new.mp3"))).toBe(`${text("new.mp3")} typed`);
    }
  });

  it("changes two names in one text without mixing them up", () => {
    expect(shown("[sound:a.mp3] and [sound:b.mp3]", "[sound:much longer.mp3] and [sound:x.mp3]")).toBe("[sound:much longer.mp3] and [sound:x.mp3]");
  });

  it("reads names as Python does: with entities, brackets and any case", () => {
    expect(shown("[Sound:a [1].MP3] x", "[sound:a [1] &amp; 2.wav] x")).toBe("[sound:a [1] &amp; 2.wav] x");
    expect(shown("[sound:a.mp3] note] x", "[sound:b.mp3] note] x")).toBe("[sound:b.mp3] note] x");
    expect(shown("[sound:odd one] [sound:a.mp3]", "[sound:other] [sound:b.mp3]")).toBe("[sound:other] [sound:b.mp3]");
    expect(shown("[sound:a].mp3. ] x", "[sound:b].wav. ] x")).toBe("[sound:b].wav. ] x");
  });

  it("gets one more sound after the one before it (SPEC C14)", () => {
    expect(shown("[sound:a.mp3]<b>typed</b>", "[sound:a.mp3] [sound:w.mp3]")).toBe("[sound:a.mp3] [sound:w.mp3]<b>typed</b>");
    expect(shown("[sound:a.mp3] [sound:b.mp3] x", "[sound:a.mp3] [sound:w.mp3] [sound:b.mp3]")).toBe("[sound:a.mp3] [sound:w.mp3] [sound:b.mp3] x");
    expect(shown("[sound:a.mp3] [sound:b.mp3]", "[sound:a.mp3] [sound:w.mp3] [sound:c.mp3]")).toBe("[sound:a.mp3] [sound:b.mp3]");
    expect(shown("[sound:a.mp3]", "[sound:w.mp3] [sound:a.mp3]")).toBe("[sound:a.mp3]");
    expect(shown("[sound:a.mp3] [sound:b.mp3] [sound:c.mp3]", "[sound:a.mp3] [sound:w.mp3] [sound:b.mp3] [sound:c.mp3]")).toBe(
      "[sound:a.mp3] [sound:w.mp3] [sound:b.mp3] [sound:c.mp3]",
    );
    expect(shown("[sound:a.mp3]", "[sound:a.mp3] [sound:w.mp3] x")).toBe("[sound:a.mp3] [sound:w.mp3]");
  });

  it("gets a sound copied into the field at its end, and loses it again (SPEC C18)", () => {
    expect(shown("<b>word</b>", "<b>word</b> [sound:c.mp3]")).toBe("<b>word</b> [sound:c.mp3]");
    expect(shown("", "[sound:c.mp3]")).toBe("[sound:c.mp3]");
    expect(shown("[sound:a.mp3] word", "[sound:a.mp3] word [sound:c.mp3]")).toBe("[sound:a.mp3] word [sound:c.mp3]");
    expect(shown("<b>word</b> [sound:c.mp3]", "<b>word</b>")).toBe("<b>word</b> ");
    expect(shown("[sound:a.mp3] x [sound:c.mp3]", "[sound:a.mp3] x")).toBe("[sound:a.mp3] x ");
    expect(shown("word", "word [sound:c.mp3] ")).toBe("word [sound:c.mp3]");
    expect(shown(" ", "[sound:c.mp3]")).toBe(" [sound:c.mp3]");
    expect(shown("[sound:c.mp3] x [sound:c.mp3]", "[sound:c.mp3] x")).toBe("[sound:c.mp3] x ");
    expect(shown("word", "[sound:c.mp3] [sound:c.mp3]")).toBe("word"); // two at once: another text
    expect(shown("[sound:a.mp3] typed", "[sound:a.mp3] [sound:c.mp3]")).toBe("[sound:a.mp3] [sound:c.mp3] typed");
  });

  it("stays as it is with more or fewer sounds, or without the caret", () => {
    expect(shown("[sound:a.mp3] [sound:b.mp3]", "[sound:c.mp3]")).toBe("[sound:a.mp3] [sound:b.mp3]");
    expect(shown("nothing", "[sound:c.mp3]")).toBe("nothing");
    expect(shown("[sound:a.mp3]", "nothing")).toBe("[sound:a.mp3]");
    expect(shown("[sound:a.mp3]", "[sound:c.mp3]", false)).toBe("[sound:a.mp3]");
  });

  it("may be missing", () => {
    container.querySelector<HTMLElement>(".rich-text-editable")!.focus();
    expect(() => showSounds(container, "[sound:c.mp3]")).not.toThrow();
    container.innerHTML = "<input>";
    container.querySelector("input")!.focus();
    expect(() => showSounds(container, "[sound:c.mp3]")).not.toThrow();
  });
});

describe("the HTML view", () => {
  let value: string;
  let changes: unknown[];

  function htmlView() {
    changes = [];
    const editor = Object.assign(document.createElement("div"), {
      className: "CodeMirror",
      tabIndex: 0,
      CodeMirror: {
        hasFocus: (): boolean => true,
        getValue: () => value,
        posFromIndex: (index: number) => index,
        replaceRange: (text: string, from: number, to: number) => {
          changes.push(text);
          value = value.slice(0, from) + text + value.slice(to);
        },
      },
    });
    container.append(editor);
    editor.focus();
    return editor;
  }

  it("gets a sound at its end, and loses it again (SPEC C18)", () => {
    htmlView();
    const after = (before: string, html: string) => {
      value = before;
      showSounds(container, html);
      return value;
    };
    expect(after("<b>word</b>", "<b>word</b> [sound:c.mp3]")).toBe("<b>word</b> [sound:c.mp3]");
    expect(after("", "[sound:c.mp3]")).toBe("[sound:c.mp3]");
    expect(after(" ", "[sound:c.mp3]")).toBe(" [sound:c.mp3]");
    expect(after("x [sound:c.mp3] y", "x y")).toBe("x  y");
    expect(changes).toEqual([" [sound:c.mp3]", "[sound:c.mp3]", "[sound:c.mp3]", ""]);
  });

  it("gets the new names around the caret, from the last to the first", () => {
    const editor = htmlView();
    value = "<b>[sound:a.mp3]</b> typed [sound:b.mp3] [sound:c.mp3]";
    showSounds(container, "<b>[sound:new a.mp3]</b> [sound:b.mp3] [sound:new &amp; c.mp3]");
    expect(value).toBe("<b>[sound:new a.mp3]</b> typed [sound:b.mp3] [sound:new &amp; c.mp3]");
    expect(changes).toEqual(["[sound:new &amp; c.mp3]", "[sound:new a.mp3]"]);

    value = "[sound:a.mp3]"; // typed since; the field has no sound any more
    showSounds(container, "nothing");
    expect(changes).toHaveLength(2);

    editor.CodeMirror.hasFocus = () => false; // the caret is in the rich text beside it
    showSounds(container, "[sound:x.mp3] [sound:y.mp3] [sound:z.mp3]");
    expect(changes).toHaveLength(2);
  });
});
