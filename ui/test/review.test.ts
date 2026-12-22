// The reviewer's part of the page (F-REV-02): our styles outweigh a card's, and the template's button opens the toolbar.
import { beforeEach, describe, expect, it, vi } from "vitest";

import { heavy } from "../src/editor/review";

const HEAVY = ":not(#_#_#_)";

describe("a selector outweighing a card's", () => {
  it("in each of its alternatives", () => {
    expect(heavy(".a, .b > c")).toBe(`.a${HEAVY},.b > c${HEAVY}`);
  });

  it("whose commas in brackets separate nothing", () => {
    expect(heavy(':is(.a,.b) [title="x,y"],.c')).toBe(`:is(.a,.b) [title="x,y"]${HEAVY},.c${HEAVY}`);
  });

  it("before a pseudo-element, which must stay last", () => {
    expect(heavy(".a:hover::before")).toBe(`.a:hover${HEAVY}::before`);
  });
});

describe("the template's button", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    HTMLElement.prototype.scrollIntoView = vi.fn();
  });
  const press = () => document.querySelector<HTMLElement>("[data-sae-open]")?.click();

  it("makes the empty place after it the field's", async () => {
    document.body.innerHTML = 'Here: <button data-sae-open="7-1"></button><div data-sae-place="7-1"></div>after';
    press();
    expect(document.body.innerHTML).toBe('Here: <div data-sae-place="7-1" id="sae-7-1"></div>after');
    const toolbar = Object.assign(document.createElement("div"), { className: "sae-controls" });
    toolbar.innerHTML = "<button id='file'></button><button data-sae-command='play'></button>";
    document.getElementById("sae-7-1")?.after(toolbar);
    await vi.waitFor(() => expect((document.activeElement as HTMLElement).dataset.saeCommand).toBe("play"));
  });

  it("in a paragraph, too, where the browser closes the paragraph before the place", () => {
    document.body.innerHTML = '<p>Here: <button data-sae-open="7-1"></button><div data-sae-place="7-1"></div></p>';
    press();
    expect(document.getElementById("sae-7-1")?.previousElementSibling?.innerHTML).toBe("Here: ");
  });

  it("does nothing on a question or in a preview, where no session stands behind it", () => {
    document.body.innerHTML = '<button data-sae-open="1"></button><div></div>';
    press();
    expect(document.body.innerHTML).toBe('<button data-sae-open="1"></button><div></div>');
  });

  it("leads to the toolbar already there when the field has a second one", () => {
    document.body.innerHTML =
      '<div id="sae-7-1"></div><div class="sae-controls"><button data-sae-command="play"></button></div><button data-sae-open="7-1"></button><div data-sae-place="7-1"></div>';
    press();
    expect(document.querySelectorAll("#sae-7-1").length).toBe(1);
    expect((document.activeElement as HTMLElement).dataset.saeCommand).toBe("play");
  });
});
