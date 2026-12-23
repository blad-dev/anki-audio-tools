// The Export dialog's page: its form, what it sends, and the destination Python answers with (F-EXP-03).
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import type { DialogEvent, DialogView } from "../src/shared/contracts";

const VIEW: DialogView = {
  view: "export",
  groups: [
    { name: "Basic", fields: ["Front", "Back"] },
    { name: "Cloze", fields: ["Text"] },
  ],
  chosen: [{ name: "Basic", fields: ["Back"] }],
};
let sent: Array<Record<string, unknown>>;
let show: (message: DialogView | DialogEvent) => void;

const find = <T extends HTMLElement = HTMLInputElement>(id: string) => document.querySelector<T>(`[data-testid="${id}"]`)!;
const startButton = () => find<HTMLButtonElement>("batch-start");
const boxes = () => [...document.querySelectorAll<HTMLInputElement>(".sae-fields input")];

function tip(node: HTMLElement): string | null {
  document.body.dispatchEvent(new Event("pointerover", { bubbles: true })); // away from the last one
  node.dispatchEvent(new Event("pointerover", { bubbles: true }));
  return document.querySelector(".sae-tooltip")!.textContent;
}

beforeAll(async () => {
  document.body.innerHTML = '<main id="sae-dialog"></main>';
  Object.assign(window, { pycmd: (message: string) => sent.push(JSON.parse(message)) });
  await import("../src/dialogs/host");
  show = (window as unknown as { __snappyDialog: typeof show }).__snappyDialog;
});

beforeEach(() => {
  sent = [];
  show(VIEW);
});

describe("The Export form", () => {
  it("starts with a zip of the fields that have audio, and needs a destination and a field", () => {
    expect(find("audio-export-mode-zip").checked).toBe(true);
    expect(boxes().map((box) => box.checked)).toEqual([false, true, false]);
    expect(startButton().disabled).toBe(true);
    expect(tip(startButton())).toBe("Export\n\nChoose where the exported audio should go first.");
    find("audio-export-choose-destination").click();
    expect(sent).toEqual([{ cmd: "choose-destination", mode: "zip" }]);
    show({ type: "destination", path: "/tmp/a.zip" });
    expect(find("audio-export-destination").value).toBe("/tmp/a.zip");
    expect(startButton().disabled).toBe(false);
    boxes()[1].click();
    expect(startButton().disabled).toBe(true);
    expect(tip(startButton())).toBe("Export\n\nChoose at least one field to export.");
  });

  it("asks for a destination again when the kind of file changes: an MP3 was called .zip", () => {
    show({ type: "destination", path: "/tmp/a.zip" });
    find("audio-export-mode-zip").click();
    expect(find("audio-export-destination").value).toBe("/tmp/a.zip");
    find("audio-export-mode-combined_mp3").click();
    expect(find("audio-export-destination").value).toBe("");
  });

  it("asks for the silence only for a combined MP3, and sends everything", () => {
    const silence = find("audio-export-silence");
    const row = silence.closest("label")!;
    expect(row.hidden).toBe(true);
    find("audio-export-mode-combined_mp3").click();
    expect(row.hidden).toBe(false);
    silence.value = "12";
    silence.dispatchEvent(new Event("input", { bubbles: true }));
    find("audio-export-normalize-volume").click();
    boxes()[2].click();
    boxes()[0].click();
    find("audio-export-choose-destination").click();
    show({ type: "destination", path: "/tmp/a.mp3" });
    startButton().click();
    expect(sent).toEqual([
      { cmd: "choose-destination", mode: "combined_mp3" },
      {
        cmd: "export-start",
        mode: "combined_mp3",
        destination: "/tmp/a.mp3",
        fields: [
          { name: "Basic", fields: ["Front", "Back"] },
          { name: "Cloze", fields: ["Text"] },
        ],
        silence_seconds: 10,
        normalize: true,
      },
    ]);
    expect(find("run-status").textContent).toBe("Starting audio export.");
    expect(document.querySelectorAll(".sae-export :is(input,button):not(:disabled)")).toHaveLength(0);
    find("batch-cancel").click();
    expect(find("run-status").textContent).toBe("Cancel requested. The current file may finish first.");
  });
});
