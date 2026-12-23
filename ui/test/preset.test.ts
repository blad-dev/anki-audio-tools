// The Preset button: its menu, the command it sends, and the graph a preset can end with (F-TB-04, F-TB-10, F-PRE-02).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { unnamed, withDefaults } from "./defaults";
import type { GraphSettings, MountData } from "../src/shared/contracts";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void };

const PRESETS = [{ id: "clean", name: "Clean & <b>loud</b>" }, { id: "fast", name: "Faster" }];
const SETTINGS: GraphSettings = { voice_range: "bass", recording_condition: "noisy", smoothness: "raw", voice_lock: "loose", connect_short_dropouts_ms: 80 };
let runtime: Runtime;
let sent: Array<Record<string, unknown>>;

const root = (ord = 0) => document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"]`)!;
const preset = (ord = 0) => root(ord).querySelector<HTMLButtonElement>('[data-sae-command="preset"]')!;
const status = () => root().querySelector(".sae-status")!.textContent;
const commands = (cmd: string) => sent.filter((command) => command.cmd === cmd);
const receive = (event: Record<string, unknown>) => runtime.receive({ note: "n1", ord: 0, ...event });
const note = (name: string): MountData => ({ note: name, fields: [{ ord: 0, files: ["a.wav"] }, { ord: 1, files: ["b.wav"] }], presets: PRESETS });

function menu(): { select: HTMLSelectElement; run: HTMLButtonElement } {
  root().querySelector<HTMLButtonElement>('[data-sae-menu="preset"]')!.click();
  return {
    select: document.querySelector<HTMLSelectElement>('[data-testid="sae-split-0-preset-select"]')!,
    run: document.querySelector<HTMLButtonElement>('[data-sae-run="preset"]')!,
  };
}

beforeEach(async () => {
  sent = [];
  (window as unknown as { pycmd: (message: string) => void }).pycmd = (message) => sent.push(JSON.parse(unnamed(message).slice("snappy:".length)));
  document.body.innerHTML = '<div class="fields"><div class="field-container" data-index="0"></div><div class="field-container" data-index="1"></div></div>';
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
  vi.spyOn(window.HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);
  vi.resetModules();
  for (const name of ["__snappy", "__snappyLazy", "__snappyTest"]) delete (window as unknown as Record<string, unknown>)[name];
  await import("../src/editor/lazy");
  await import("../src/editor/core");
  runtime = withDefaults((window as unknown as { __snappy: Runtime }).__snappy);
  runtime.mount(note("n1"));
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("The Preset button (F-TB-10)", () => {
  it("runs the first preset at first, and its title names it as it is written", () => {
    expect(preset().textContent).toBe("Preset");
    preset().dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect(preset().title).toBe("Running Clean & <b>loud</b>...");
    preset().click();
    expect(commands("preset")).toEqual([{ cmd: "preset", note: "n1", ord: 0, file: 0, id: "clean" }]);
    expect(status()).toBe("Running Clean & <b>loud</b>...");
    expect(root(1).dataset.busy).toBe("true");
    preset(1).click();
    expect(commands("preset")).toHaveLength(1);
  });

  it("its menu picks another one for this field, until the note changes", () => {
    const { select, run } = menu();
    expect(Array.from(select.options, (option) => option.textContent)).toEqual(PRESETS.map(({ name }) => name));
    expect(select.value).toBe("0");
    select.value = "1";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(preset().title).toBe("Running Faster...");
    expect(preset(1).title).toBe("Running Clean & <b>loud</b>...");
    run.click();
    expect(commands("preset")).toEqual([{ cmd: "preset", note: "n1", ord: 0, file: 0, id: "fast" }]);
    expect(document.querySelector('[data-testid="sae-split-0-preset-select"]')).toBeNull();
    runtime.mount(note("n2"));
    expect(preset().title).toBe("Running Clean & <b>loud</b>...");
  });
});

describe("A preset with a graph (F-PRE-02)", () => {
  it("draws the new file with the preset's own settings and locks nothing", () => {
    preset().click();
    receive({ type: "field", file: 0, filename: "a__aqe_1.wav", html: "[sound:a__aqe_1.wav]", text: "Clean" });
    expect(root().dataset.busy).not.toBe("true");
    receive({ type: "draw", settings: SETTINGS });
    expect(commands("analyze")).toEqual([{ cmd: "analyze", note: "n1", ord: 0, file: 0, settings: SETTINGS }]);
    expect(root().dataset.busy).not.toBe("true");
    expect(root().querySelector('[data-sae-command="graph"]')!.textContent).toBe("Redraw");
    // Redraw goes back to the field's own settings.
    receive({ type: "graph", file: 0, filename: "a__aqe_1.wav", duration_ms: 100, times_ms: [0, 10], pitch_hz: [null, null], intensity: [0, 1], decoder: "praat" });
    root().querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!.click();
    expect(commands("analyze")[1].settings).toMatchObject({ voice_range: "general" });
  });

  it("alone is a Graph click with the preset's settings", () => {
    vi.useFakeTimers();
    preset().click();
    receive({ type: "draw", settings: SETTINGS });
    vi.advanceTimersByTime(500);
    expect(commands("analyze").map(({ settings }) => settings)).toEqual([SETTINGS]);
    expect(status()).toBe("Analyzing...");
    expect(root().dataset.busy).toBe("true");
    vi.useRealTimers();
  });
});
