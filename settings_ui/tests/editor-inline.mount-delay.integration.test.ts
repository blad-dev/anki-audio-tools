import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as fieldController from "../src/editor-inline/field-controller.js";
import type { EditorRuntimeConfig } from "../src/editor-inline/editor-runtime-types.js";
import { disposeEditorRuntime, initializeEditorRuntime } from "../src/editor-inline/runtime.js";
import { bridgeCommands, muteConsole, renderFields } from "./editor-inline.integration.helpers.js";

const KEY_REPEAT_MS = 33;

let nextNoteId = 1;
let testStartMs = 0;

describe("controls while skipping through notes", () => {
  let restoreConsole: () => void;

  beforeEach(() => {
    restoreConsole = muteConsole();
    vi.useFakeTimers();
    renderFields();
    // The fake clock starts again for each test, but the runtime remembers the last note.
    testStartMs += 100_000;
    vi.advanceTimersByTime(testStartMs);
  });

  afterEach(() => {
    disposeEditorRuntime();
    vi.useRealTimers();
    restoreConsole();
    vi.restoreAllMocks();
  });

  it("builds the controls of a single note at once", () => {
    loadNote();
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("builds the controls at once when the next note follows after a break", () => {
    loadNote();
    vi.advanceTimersByTime(500);

    loadNote();
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("builds only the controls of the note that stays selected", () => {
    const mount = vi.spyOn(fieldController, "mountController");
    for (let note = 0; note < 20; note += 1) {
      loadNote();
      vi.advanceTimersByTime(KEY_REPEAT_MS);
    }
    const builtWhileSkipping = new Set(mount.mock.calls.map(([target]) => target.sourceFilename));
    expect(mountedSources()).toEqual([]);

    vi.advanceTimersByTime(200);

    expect(builtWhileSkipping.size).toBe(1);
    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("leaves the rebuilt fields of a skipped note alone", async () => {
    skipToNote();

    renderFields();
    await vi.advanceTimersByTimeAsync(KEY_REPEAT_MS);

    expect(mountedSources()).toEqual([]);
  });

  it("restores the controls when Anki rebuilds the fields after the delay", async () => {
    skipToNote();
    await vi.advanceTimersByTimeAsync(200);
    const field = document.getElementById("f0")!.textContent;

    renderFields();
    document.getElementById("f0")!.textContent = field;
    expect(mountedSources()).toEqual([]);
    await vi.advanceTimersByTimeAsync(0);

    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("restores the controls of a reloaded note at once", () => {
    skipToNote();
    vi.advanceTimersByTime(200);

    loadNote(nextNoteId - 1);
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("keeps waiting when a skipped note is loaded twice", () => {
    skipToNote();

    loadNote(nextNoteId - 1);
    vi.advanceTimersByTime(KEY_REPEAT_MS);

    expect(mountedSources()).toEqual([]);
    vi.advanceTimersByTime(200);
    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("builds the controls of a single note at once when it is loaded twice", () => {
    loadNote();
    loadNote(nextNoteId - 1);
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("builds the controls at once when the note is unknown", () => {
    loadNote(null);
    vi.advanceTimersByTime(KEY_REPEAT_MS);

    loadNote(null);
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toHaveLength(1);
  });

  it("does not count the time for building the controls as a break", () => {
    const mount = fieldController.mountController;
    vi.spyOn(fieldController, "mountController").mockImplementationOnce((target) => {
      vi.spyOn(performance, "now").mockReturnValue(performance.now() + 400);
      return mount(target);
    });
    loadNote();
    vi.advanceTimersByTime(0);

    loadNote();
    vi.advanceTimersByTime(0);

    expect(mountedSources()).toEqual([]);
    vi.advanceTimersByTime(200);
    expect(mountedSources()).toEqual([source(nextNoteId - 1)]);
  });

  it("builds nothing when the editor is closed during the delay", () => {
    skipToNote();

    disposeEditorRuntime();
    vi.advanceTimersByTime(5000);

    expect(mountedSources()).toEqual([]);
  });

  it("builds the controls once when Anki asks for them during the delay", () => {
    skipToNote();

    window.__aqeScan?.();
    const controls = document.querySelector(".aqe-controls");
    vi.advanceTimersByTime(5000);

    expect(controls).not.toBeNull();
    expect(document.querySelectorAll(".aqe-controls")).toHaveLength(1);
    expect(document.querySelector(".aqe-controls")).toBe(controls);
  });

  it("does not analyze the audio of skipped notes", async () => {
    for (let note = 0; note < 10; note += 1) {
      loadNote(nextNoteId, { showGraphByDefault: true });
      await vi.advanceTimersByTimeAsync(KEY_REPEAT_MS);
    }
    const before = analysisRequests();
    await vi.advanceTimersByTimeAsync(200);

    expect(before).toBeLessThanOrEqual(1);
    expect(analysisRequests()).toBe(before + 1);
  });
});

function loadNote(noteId: number | null = nextNoteId, config: Partial<EditorRuntimeConfig> = {}): void {
  if (noteId === nextNoteId) nextNoteId += 1;
  document.getElementById("f0")!.textContent = `[sound:${source(noteId)}]`;
  initializeEditorRuntime({
    audioFieldIndices: [0],
    backendEditorContext: { backendMediaGeneration: 1, editorSessionId: 1, noteId },
    ...config,
  });
}

/** Loads two notes in quick succession; the controls of the second one are still missing. */
function skipToNote(): void {
  loadNote();
  vi.advanceTimersByTime(KEY_REPEAT_MS);
  loadNote();
  vi.advanceTimersByTime(KEY_REPEAT_MS);
  expect(mountedSources()).toEqual([]);
}

function source(noteId: number | null): string {
  return `note ${noteId ?? "unknown"}.mp3`;
}

function mountedSources(): Array<string | undefined> {
  return Array.from(document.querySelectorAll<HTMLElement>(".aqe-controls"))
    .map((controls) => controls.dataset.aqeSourceFilename);
}

function analysisRequests(): number {
  return bridgeCommands().filter((command) => command === "aqe:analyze-field").length;
}
