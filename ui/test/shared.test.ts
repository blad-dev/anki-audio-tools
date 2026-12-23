// Small decisions the editor and the dialogs share, asked directly: links, tooltips, menu kinds and number limits.
import { describe, expect, it } from "vitest";

import { errorPage } from "../src/editor/links";
import { clampCap, pauseNumber, pauseNumbersOf } from "../src/editor/options";
import { RESOURCES } from "../src/editor/resources";
import { formatLabel, needsEngine } from "../src/editor/shared";
import { tooltipText } from "../src/editor/tooltip";

function button(attributes: Record<string, string>, text = ""): HTMLButtonElement {
  const node = document.createElement("button");
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.textContent = text;
  return node;
}

describe("the links (SPEC D13)", () => {
  it("take problems and ideas to this version's own repository", () => {
    expect(RESOURCES.slice(1).map(([, address]) => address)).toEqual([
      "https://github.com/blad-dev/snappy-audio-editor/issues",
      "https://github.com/blad-dev/snappy-audio-editor/discussions",
    ]);
  });
});

describe("the help page of an error (SPEC D13)", () => {
  it("is there for the codes the help pages explain, and only for them", () => {
    expect(errorPage("AQE-MEDIA-001")).toMatch(/\/errors\/AQE-MEDIA-001\/$/);
    expect(errorPage("AQE-MEDIA-002")).toMatch(/\/errors\/AQE-MEDIA-002\/$/);
    for (const code of ["AQE-MEDIA-003", "NEW-AQE-MEDIA-001", "AQE-MEDIA-0011"]) expect(errorPage(code)).toBeNull();
  });
});

describe("a control's tooltip (F-STA-02)", () => {
  it("starts with an icon button's name", () => {
    expect(tooltipText(button({ "aria-label": "Folder" }), "Show the file", "")).toBe("Folder\nShow the file");
    expect(tooltipText(button({}, "Folder"), "Show the file", "")).toBe("Folder\nShow the file");
  });

  it("says nothing twice: neither a name its title starts with nor a reason that is in it", () => {
    expect(tooltipText(button({}, "Folder"), "Folder\nShow the file", "")).toBe("Folder\nShow the file");
    expect(tooltipText(button({}, "Folder"), "Wait for the edit.", "Wait for the edit.")).toBe("Folder\nWait for the edit.");
  });
});

describe("what a control is", () => {
  it("needs the engine for a command that makes audio, not for the others or a control without a command", () => {
    expect(needsEngine(button({ "data-sae-command": "faster" }))).toBe(true);
    expect(needsEngine(button({ "data-sae-menu": "denoise" }))).toBe(true);
    expect(needsEngine(button({ "data-sae-command": "undo" }))).toBe(false);
    expect(needsEngine(button({}))).toBe(false);
  });
});

describe("the name of a file format", () => {
  it("is what the file ends with, but for the one that stays", () => {
    expect(["source", "mp3", "wav"].map((format) => formatLabel(format as Parameters<typeof formatLabel>[0]))).toEqual(["Same as source", "MP3", "WAV"]);
  });
});

describe("the numbers a user types", () => {
  it("are cut to milliseconds for a length, and kept as typed for a level", () => {
    const [threshold, length] = pauseNumbersOf("silencedetect");
    expect(pauseNumber(threshold, -30.1234)).toBe(-30.1234);
    expect(pauseNumber(length, 0.50049)).toBe(0.5);
  });

  it("go to the lower of two MP3 sample rates that are as near", () => {
    expect(clampCap("size_reduction_sample_rate_hz", 14000)).toBe(12000);
    expect(clampCap("size_reduction_sample_rate_hz", 14001)).toBe(16000);
  });
});
