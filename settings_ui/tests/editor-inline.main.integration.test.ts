import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { muteConsole, renderFields } from "./editor-inline.integration.helpers.js";

describe("editor program entry point", () => {
  let restoreConsole: () => void;

  beforeAll(async () => {
    const restore = muteConsole();
    await import("../src/editor-inline/main.js");
    restore();
  }, 30_000);

  beforeEach(() => {
    restoreConsole = muteConsole();
    renderFields();
    vi.useFakeTimers();
  });

  afterEach(() => {
    window.__aqeEditorDispose?.();
    vi.useRealTimers();
    restoreConsole();
    vi.restoreAllMocks();
  });

  function loadNote(filename: string): void {
    document.getElementById("f0")!.textContent = `[sound:${filename}]`;
    window.__AQE_EDITOR_CONFIG__ = { audioFieldIndices: [0] };
    window.__aqeEditorInitialize?.();
    vi.advanceTimersByTime(1000);
  }

  it("replaces the controls for the next note without adding global listeners again", () => {
    loadNote("first note.mp3");
    const previousControls = document.querySelector(".aqe-controls");
    const addListener = vi.spyOn(window, "addEventListener");

    loadNote("next note.mp3");

    const controls = Array.from(document.querySelectorAll<HTMLElement>(".aqe-controls"));
    expect(controls.map((node) => node.dataset.aqeSourceFilename)).toEqual(["next note.mp3"]);
    expect(controls[0]).not.toBe(previousControls);
    expect(addListener.mock.calls.map(([type]) => type)).not.toContain("error");
  });
});
