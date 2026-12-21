// The inline graph as the page sees it: the Graph/Redraw button, the analyze command, the drawn series, the
// graph area's own controls and the Graph popover (F-TB-07, F-GRA-01, F-GRA-03, F-GRA-11).
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { GraphEvent, MountData } from "../src/shared/contracts";
import { axisLabels, columnPeaks, formatTime, graphModel, pitchAt } from "../src/editor/graph";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void };
type GraphApi = {
  graph(ord: number): Record<string, unknown> & { settings: Record<string, unknown> };
  setCursor(ord: number, ms: number): unknown;
};

async function loadRuntime(lazy = true): Promise<Runtime> {
  vi.resetModules();
  delete (window as { __snappy?: unknown }).__snappy;
  delete (window as { __snappyLazy?: unknown }).__snappyLazy;
  document.head.querySelectorAll("script").forEach((node) => node.remove());
  if (lazy) await import("../src/editor/lazy");
  await import("../src/editor/core");
  return (window as unknown as { __snappy: Runtime }).__snappy;
}

function api(): GraphApi {
  return (window as unknown as { __snappyTest: GraphApi }).__snappyTest;
}

function root(ord = 0): HTMLElement {
  return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"]`)!;
}

function graphButton(ord = 0): HTMLButtonElement {
  return root(ord).querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!;
}

function analyzeCommands(): Array<Record<string, unknown>> {
  return sent.map((message) => JSON.parse(message.slice("snappy:".length))).filter((command) => command.cmd === "analyze");
}

/** Past the wait for an analysis that is there at once (SHOW_ANALYZING_MS). */
function analyzingShown(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 40));
}

function track(filename: string, extra: Partial<GraphEvent> = {}): GraphEvent {
  return {
    type: "graph",
    note: "n1",
    ord: 0,
    file: 0,
    filename,
    duration_ms: 1000,
    pitch_min_hz: 100,
    pitch_max_hz: 300,
    times_ms: [0, 10, 20, 30, 40, 50],
    pitch_hz: [100, 150, null, 200, 250, 300],
    intensity: [0, 0.5, 1, 0.5, 0.2, 0],
    decoder: "praat",
    ...extra,
  };
}

let sent: string[];

beforeEach(() => {
  sent = [];
  (window as unknown as { pycmd: (message: string) => void }).pycmd = (message) => sent.push(message);
  delete (window as { __snappyQ?: unknown }).__snappyQ;
  delete (window as { __snappyE?: unknown }).__snappyE;
  delete (window as { __snappyTest?: unknown }).__snappyTest;
  document.body.innerHTML =
    '<div class="fields"><div class="field-container" data-index="0"></div><div class="field-container" data-index="1"></div></div>';
  vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockReturnValue(4);
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
});

describe("the series the graph draws", () => {
  it("formats times as the original did: ms below 2 s, seconds with two decimals above", () => {
    expect(formatTime(0, 1999)).toBe("0 ms");
    expect(formatTime(999.6, 1999)).toBe("1000 ms");
    expect(formatTime(7000, 14000)).toBe("7.00s");
  });

  it("labels start, middle and end, without repeating a label", () => {
    expect(axisLabels(1000)).toEqual(["0 ms", "500 ms", "1000 ms"]);
    expect(axisLabels(14000)).toEqual(["0.00s", "7.00s", "14.00s"]);
    expect(axisLabels(1)).toEqual(["0 ms", "1 ms"]);
  });

  it("breaks the pitch line at unvoiced frames and skips single points", () => {
    const model = graphModel(track("a.wav", { pitch_hz: [100, 150, null, 200, null, 300] }));
    expect(model.paths.map((path) => path.length)).toEqual([2]);
    expect(model.pitchPoints).toBe(2);
    expect(model.intensityPoints).toBe(6);
  });

  it("keeps the loudest frame of each pixel column for the intensity area, as a 60 s clip has ~5 per column", () => {
    expect(columnPeaks([0.1, 0.5, 0.9, 1.2, 1.8, 3.4], [0.2, 0.7, 0.4, 0.1, 0.3, 0.5])).toEqual([
      [0.5, 0.7],
      [1.8, 0.3],
      [3.4, 0.5],
    ]);
    expect(columnPeaks([], [])).toEqual([]);
    expect(columnPeaks([2, 7], [0.5, Number.NaN])).toEqual([[2, 0.5], [7, 0]]);
  });

  it("reads the pitch under the cursor between voiced frames, and none beside an unvoiced one", () => {
    const series = track("a.wav");
    expect(pitchAt(series, 0)).toBe(100);
    expect(pitchAt(series, 5)).toBe(125);
    expect(pitchAt(series, 15)).toBeNull();
    expect(pitchAt(series, 45)).toBe(275);
    expect(pitchAt(series, 60)).toBeNull();
  });
});

describe("the Graph button", () => {
  async function mounted(lazy = true): Promise<Runtime> {
    const runtime = await loadRuntime(lazy);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true });
    return runtime;
  }

  it("comes after Play with the original's label and tooltip, and the graph is hidden", async () => {
    await mounted();
    const commands = Array.from(root().querySelectorAll("[data-sae-command]"), (node) => node.getAttribute("data-sae-command"));
    expect(commands.slice(0, 2)).toEqual(["play", "graph"]);
    expect(graphButton().textContent).toBe("Graph");
    expect(graphButton().title).toBe("Draw a pitch/intensity graph");
    expect(api().graph(0)).toMatchObject({ active: false, hidden: true, hasTrack: false, graphButtonLabel: "Graph", graphButtonState: "graph" });
  });

  it("asks Python to analyze the field's file with its graph settings, locks the toolbar and shows Analyzing", async () => {
    await mounted();
    graphButton().click();
    expect(analyzeCommands()).toEqual([
      {
        cmd: "analyze",
        note: "n1",
        ord: 0,
        file: 0,
        settings: { voice_range: "general", recording_condition: "auto", smoothness: "very_smooth", voice_lock: "balanced", connect_short_dropouts_ms: 240 },
      },
    ]);
    await analyzingShown();
    const status = root().querySelector<HTMLElement>(".sae-status")!;
    expect(status.textContent).toBe("Analyzing...");
    expect(status.classList.contains("sae-spin")).toBe(true);
    expect(api().graph(0)).toMatchObject({ active: true, allButtonsDisabled: true, graphButtonLabel: "Redraw", graphButtonState: "redraw" });
    expect(graphButton().title).toBe("Redraw the pitch graph");
  });

  it("runs no other command and does not touch the toolbar while an analysis may be there at once", async () => {
    const runtime = await mounted();
    const before = root().outerHTML;
    graphButton().click();
    graphButton().click();
    expect(analyzeCommands().length).toBe(1);
    expect(root().outerHTML).toBe(before);
    runtime.receive(track("a.wav"));
    expect(api().graph(0)).toMatchObject({ hasTrack: true, allButtonsDisabled: false, graphButtonLabel: "Redraw" });
    await analyzingShown();
    expect(api().graph(0)).toMatchObject({ hasTrack: true, allButtonsDisabled: false, status: "" });
  });

  it("draws the analysis it gets back and unlocks the toolbar", async () => {
    const runtime = await mounted();
    graphButton().click();
    runtime.receive(track("a.wav"));
    expect(api().graph(0)).toMatchObject({
      hidden: false,
      hasTrack: true,
      durationMs: 1000,
      sourceFilename: "a.wav",
      decoder: "praat",
      pitchPaths: 2,
      pitchPoints: 5,
      intensityPoints: 6,
      cursorVisible: true,
      cursorMs: 0,
      flag: "0 ms / 100 Hz",
      xAxisLabels: ["0 ms", "500 ms", "1000 ms"],
      allButtonsDisabled: false,
      analyses: 1,
    });
    expect(root().querySelector(".sae-status")!.textContent).toBe("");
    const graph = root().querySelector<HTMLElement>(".sae-graph")!;
    expect(graph.nextElementSibling).toBe(root().querySelector(".sae-status"));
    expect(graph.querySelector("canvas")!.getAttribute("aria-label")).toBe("Audio pitch and intensity visualization");
  });

  it("draws once the drawing code arrives when the analysis came first", async () => {
    const runtime = await mounted(false);
    graphButton().click();
    runtime.receive(track("a.wav"));
    expect(api().graph(0)).toMatchObject({ hasTrack: false, allButtonsDisabled: false });
    const script = document.head.querySelector<HTMLScriptElement>('script[src*="editor-lazy.js"]')!;
    await import("../src/editor/lazy");
    script.onload!(new Event("load"));
    expect(api().graph(0)).toMatchObject({ hasTrack: true, sourceFilename: "a.wav" });
  });

  it("shows a failed analysis's error and draws nothing", async () => {
    const runtime = await mounted();
    graphButton().click();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", code: "AQE-GRAPH-001", text: "bad file", title: "" });
    expect(api().graph(0)).toMatchObject({ hasTrack: false, allButtonsDisabled: false, statusKind: "error", status: "AQE-GRAPH-001: bad file" });
    expect(root().querySelector(".sae-status")!.classList.contains("sae-spin")).toBe(false);
    expect(root().querySelector(".sae-graph")).toBeNull();
    expect(api().graph(0)).toMatchObject({ active: false, graphButtonLabel: "Graph" });
  });

  it("clears the graph area at Redraw while the engine analyzes again", async () => {
    const runtime = await mounted();
    graphButton().click();
    await analyzingShown();
    expect(api().graph(0)).toMatchObject({ hidden: false, hasTrack: false });
    runtime.receive(track("a.wav"));
    graphButton().click();
    await analyzingShown();
    expect(api().graph(0)).toMatchObject({ hidden: false, hasTrack: false, cursorVisible: false, allButtonsDisabled: true });
    runtime.receive(track("a.wav"));
    expect(api().graph(0)).toMatchObject({ hasTrack: true, cursorVisible: true, analyses: 2 });
  });

  it("drops an analysis of a file the field no longer shows", async () => {
    const runtime = await mounted();
    graphButton().click();
    runtime.receive(track("old.wav"));
    expect(api().graph(0)).toMatchObject({ hasTrack: false, allButtonsDisabled: false, analyses: 0 });
  });

  it("re-analyzes the edited file by itself while the graph is shown, without stopping playback", async () => {
    const runtime = await mounted();
    graphButton().click();
    runtime.receive(track("a.wav"));
    api().setCursor(0, 500);
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a__aqe_1.wav", html: "", text: "Increased speed to x1.5." });
    expect(analyzeCommands().length).toBe(2);
    expect(api().graph(0)).toMatchObject({ allButtonsDisabled: false });
    const playback = (window as unknown as { __snappyTest: { playback(ord: number): { state: string } } }).__snappyTest.playback;
    expect(playback(0).state).toBe("playing");
    runtime.receive(track("a__aqe_1.wav"));
    expect(api().graph(0)).toMatchObject({ sourceFilename: "a__aqe_1.wav", cursorMs: 0, analyses: 2, graphButtonLabel: "Redraw" });
    expect(root().querySelector(".sae-status")!.textContent).toBe("Increased speed to x1.5.");
    expect(playback(0).state).toBe("playing");
  });

  it("does not analyze after an edit when no graph was asked for", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a__aqe_1.wav", html: "", text: "" });
    expect(analyzeCommands()).toEqual([]);
  });

  it("hides the graph and resets the button when the note changes", async () => {
    const runtime = await mounted();
    graphButton().click();
    runtime.receive(track("a.wav"));
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["b.wav"] }], test: true });
    expect(api().graph(0)).toMatchObject({ active: false, hidden: true, hasTrack: false, graphButtonLabel: "Graph", graphButtonState: "graph" });
    expect(root().querySelector(".sae-graph")).toBeNull();
  });
});

describe("the graph area's controls", () => {
  async function drawn(toolbar?: MountData["toolbar"]): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, ...(toolbar ? { toolbar } : {}) });
    graphButton().click();
    runtime.receive(track("a.wav"));
    sent = [];
    return runtime;
  }

  it("has a Play rail with exactly one button, which plays and pauses like Play", async () => {
    await drawn();
    const rail = root().querySelector<HTMLElement>('[data-testid="sae-graph-action-rail-0"]')!;
    expect(rail.querySelectorAll("button").length).toBe(1);
    const play = rail.querySelector<HTMLButtonElement>('[data-testid="sae-graph-play-0"]')!;
    play.click();
    expect(play.getAttribute("aria-label")).toBe("Pause");
    expect(root().querySelector('.sae-split [data-sae-command="play"]')!.textContent).toBe("Pause");
  });

  it("has no Play rail button when the toolbar hides Play", async () => {
    await drawn([{ command: "graph", mode: "text" }]);
    expect(root().querySelector('[data-testid="sae-graph-action-rail-0"] button')).toBeNull();
  });

  it("re-analyzes at once with the field's new voice or hole bridging, keeping the toolbar usable", async () => {
    await drawn();
    const voice = root().querySelector<HTMLSelectElement>('[data-testid="sae-graph-voice-range-0"]')!;
    expect(voice.value).toBe("general");
    voice.value = "child";
    voice.dispatchEvent(new Event("change", { bubbles: true }));
    const holes = root().querySelector<HTMLInputElement>('[data-testid="sae-graph-connect-dropouts-0"]')!;
    expect(holes.value).toBe("240");
    holes.value = "90";
    holes.dispatchEvent(new Event("input", { bubbles: true }));
    expect(analyzeCommands().map((command) => command.settings)).toEqual([
      expect.objectContaining({ voice_range: "child", connect_short_dropouts_ms: 240 }),
      expect.objectContaining({ voice_range: "child", connect_short_dropouts_ms: 90 }),
    ]);
    expect(api().graph(0)).toMatchObject({ allButtonsDisabled: false, settings: expect.objectContaining({ voice_range: "child" }) });
  });

  it("clamps hole bridging into 0..500 when the field loses focus", async () => {
    await drawn();
    const holes = root().querySelector<HTMLInputElement>('[data-testid="sae-graph-connect-dropouts-0"]')!;
    holes.value = "9000";
    holes.dispatchEvent(new Event("change", { bubbles: true }));
    expect(holes.value).toBe("500");
    expect(api().graph(0).settings.connect_short_dropouts_ms).toBe(500);
  });
});

describe("the Graph popover", () => {
  async function opened(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true });
    root().querySelector<HTMLButtonElement>('[data-sae-menu="graph"]')!.click();
    return runtime;
  }

  function popover(): HTMLElement {
    return document.querySelector<HTMLElement>(".sae-menu")!;
  }

  it("asks about the speaker and the surroundings, with the field's values checked", async () => {
    await opened();
    expect(popover().textContent).toContain("To draw an accurate graph, we need to know some details about the speaker and surroundings.");
    for (const title of ["Speaker's voice", "Recording condition", "Voice lock", "Smoothness", "Connect holes in graph"]) {
      expect(popover().textContent).toContain(title);
    }
    const checked = Array.from(popover().querySelectorAll('[aria-checked="true"]'), (node) => node.getAttribute("data-testid"));
    expect(checked).toEqual([
      "sae-graph-voice-range-general",
      "sae-graph-recording-condition-auto",
      "sae-graph-voice-lock-balanced",
      "sae-graph-smoothness-very_smooth",
    ]);
    expect(popover().querySelector('[data-testid="sae-graph-smoothness-raw"]')!.getAttribute("title")).toContain("Least smoothed graph.");
  });

  it("changes the field's value without drawing; Draw draws with it", async () => {
    await opened();
    popover().querySelector<HTMLButtonElement>('[data-testid="sae-graph-smoothness-raw"]')!.click();
    expect(analyzeCommands()).toEqual([]);
    expect(api().graph(0).settings.smoothness).toBe("raw");
    const slider = popover().querySelector<HTMLInputElement>('[data-testid="sae-graph-connect-dropouts-slider"]')!;
    slider.value = "60";
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    expect(popover().textContent).toContain("60 ms");
    popover().querySelector<HTMLButtonElement>('[data-testid="sae-graph-draw"]')!.click();
    expect(analyzeCommands().map((command) => command.settings)).toEqual([
      expect.objectContaining({ smoothness: "raw", connect_short_dropouts_ms: 60 }),
    ]);
    expect(document.querySelector(".sae-menu")).toBeNull();
  });

  it("promotes all five graph settings to the defaults", async () => {
    await opened();
    popover().querySelector<HTMLButtonElement>("[data-sae-save]")!.click();
    const defaults = sent.map((message) => JSON.parse(message.slice("snappy:".length))).find((command) => command.cmd === "defaults");
    expect(defaults.values).toEqual({
      graph_voice_range: "general",
      graph_recording_condition: "auto",
      graph_smoothness: "very_smooth",
      graph_voice_lock: "balanced",
      graph_connect_short_dropouts_ms: 240,
    });
  });
});
