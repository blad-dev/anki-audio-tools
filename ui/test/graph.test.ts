// The inline graph as the page sees it: the Graph/Redraw button, the analyze command, the drawn series, the
// graph area's own controls and the Graph popover (F-TB-07, F-GRA-01, F-GRA-03, F-GRA-11).
import { unnamed, withDefaults } from "./defaults";
import type { FieldControls, Mark } from "../src/editor/shared";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { GraphEvent, MountData, QuickSettings, ToolbarButton } from "../src/shared/contracts";
import { defaultMarkers, shiftEdge, toggleMarker } from "../src/editor/markers";
import { axisLabels, columnPeaks, formatTime, graphModel, pitchAt, pitchAxisLabels } from "../src/editor/graph-model";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void };
type GraphApi = {
  graph(ord: number): Record<string, unknown> & { settings: Record<string, unknown> };
  setCursor(ord: number, ms: number): unknown;
  setViewport(ord: number, startMs: number, endMs: number): unknown;
};

async function loadRuntime(lazy = true): Promise<Runtime> {
  vi.resetModules();
  delete (window as { __snappy?: unknown }).__snappy;
  delete (window as { __snappyLazy?: unknown }).__snappyLazy;
  document.head.querySelectorAll("script").forEach((node) => node.remove());
  if (lazy) await import("../src/editor/lazy");
  await import("../src/editor/test-api");
  await import("../src/editor/core");
  return withDefaults((window as unknown as { __snappy: Runtime }).__snappy);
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
  (window as unknown as { pycmd: (message: string) => void }).pycmd = (message) => sent.push(unnamed(message));
  delete (window as { __snappyQ?: unknown }).__snappyQ;
  delete (window as { __snappyE?: unknown }).__snappyE;
  delete (window as { __snappyTest?: unknown }).__snappyTest;
  document.body.innerHTML =
    '<div class="fields"><div class="field-container" data-index="0"></div><div class="field-container" data-index="1"></div></div>';
  vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockReturnValue(4);
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
});

/** The tooltip of a button, once the pointer has reached its toolbar (the texts are in editor-lazy.js). */
function titleOf(node: HTMLElement): string {
  // Not on the button itself: a hovered one lends its title to the tooltip.
  node.closest(".sae-controls")!.dispatchEvent(new Event("pointerover", { bubbles: true }));
  return node.title;
}

describe("the graph's Play button while a sound plays (F-GRA-03)", () => {
  const looks = () => {
    const [bar, graph] = Array.from(root().querySelectorAll<HTMLElement>('[data-sae-command="play"]:not(.sae-selection-toolbar *)'));
    return [bar.textContent, graph.getAttribute("aria-label"), graph.innerHTML];
  };

  it("shows what goes on when the graph appears, not when it was prepared", async () => {
    vi.spyOn(window.HTMLMediaElement.prototype, "play").mockResolvedValue();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, graph: true } as unknown as MountData);
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(1));
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    runtime.receive(track("a.wav"));
    const [bar, label, playing] = looks();
    expect([bar, label]).toEqual(["Pause", "Pause"]);
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    expect(looks()[1]).not.toBe("Pause");
    expect(looks()[2]).not.toBe(playing);
  });

  it("does not go on showing Pause when the sound ended before the graph appeared", async () => {
    vi.spyOn(window.HTMLMediaElement.prototype, "play").mockResolvedValue();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], play: { repeat: false, pause: 0 }, hear: true, test: true, graph: true } as unknown as MountData);
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(1));
    expect(root().querySelector('[data-sae-command="play"]')!.textContent).toBe("Pause");
    root().querySelector("audio")!.dispatchEvent(new Event("ended"));
    runtime.receive(track("a.wav"));
    expect(looks().slice(0, 2)).toEqual(["Play", "Play"]);
  });
});

describe("the series the graph draws", () => {
  it("formats times as the original did: ms below 2 s, seconds with two decimals above", () => {
    expect(formatTime(0, 1999)).toBe("0 ms");
    expect(formatTime(999.6, 1999)).toBe("1000 ms");
    expect(formatTime(7000, 14000)).toBe("7.00s");
    expect(formatTime(1000, 2000)).toBe("1.00s");
  });

  it("labels start, middle and end, without repeating a label", () => {
    expect(axisLabels(1000)).toEqual(["0 ms", "500 ms", "1000 ms"]);
    expect(axisLabels(14000)).toEqual(["0.00s", "7.00s", "14.00s"]);
    expect(axisLabels(1)).toEqual(["0 ms", "1 ms"]);
  });

  it("labels the pitch axis with the clip's own highest and lowest Hz, none without a voiced frame (F-GRA-01)", () => {
    expect(pitchAxisLabels(100.4, 299.6)).toEqual(["300 Hz", "100 Hz"]);
    expect(pitchAxisLabels(null, null)).toEqual([]);
    expect(pitchAxisLabels(120, null)).toEqual([]);
    expect(pitchAxisLabels(null, 120)).toEqual([]);
  });

  it("breaks the pitch line at unvoiced frames and skips single points", () => {
    const model = graphModel(track("a.wav", { pitch_hz: [100, 150, null, 200, null, 300] }));
    expect(model.paths).toEqual([[[0, 100], [10, 150]]]);
    expect(model.pitchPoints).toBe(2);
    expect(model.intensityPoints).toBe(6);
  });

  it("keeps the loudest frame of each pixel column for the intensity area, as a 60 s clip has ~5 per column", () => {
    expect(columnPeaks([0.1, 0.5, 0.9, 1.2, 1.8, 3.4], [0.2, 0.7, 0.4, 0.1, 0.3, 0.5])).toEqual([
      [0.5, 0.7],
      [1.8, 0.3],
      [3.4, 0.5],
    ]);
    expect(columnPeaks([0.1, 0.5], [0.5, 0.5])).toEqual([[0.1, 0.5]]);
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

  it("reads a voiced frame's own pitch also beside unvoiced ones, up to the last frame, and none outside the frames", () => {
    const series = { times_ms: [10, 20, 30, 40, 50], pitch_hz: [null, 200, null, 220, 240] };
    expect([10, 15, 20, 25, 30, 35, 40, 50].map((ms) => pitchAt(series, ms))).toEqual([null, null, 200, null, null, null, 220, 240]);
    expect(pitchAt({ times_ms: [10, 20], pitch_hz: [100, 200] }, 5)).toBeNull();
    expect(pitchAt({ times_ms: [], pitch_hz: [] }, 0)).toBeNull();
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
    expect(titleOf(graphButton())).toBe("Draw a pitch/intensity graph");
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
    expect(root().querySelector<HTMLButtonElement>(".sae-graph-play")!.disabled).toBe(true);
    expect(status.classList.contains("sae-spin")).toBe(true);
    expect(api().graph(0)).toMatchObject({ active: true, allButtonsDisabled: true, graphButtonLabel: "Redraw", graphButtonState: "redraw" });
    expect(titleOf(graphButton())).toBe("Redraw the pitch graph");
  });

  it("runs no other command and does not touch the toolbar while an analysis may be there at once", async () => {
    const runtime = await mounted();
    titleOf(graphButton());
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
      yAxisLabels: ["300 Hz", "100 Hz"],
      allButtonsDisabled: false,
      analyses: 1,
    });
    expect(root().querySelector(".sae-status")!.textContent).toBe("");
    const graph = root().querySelector<HTMLElement>(".sae-graph")!;
    expect(graph.nextElementSibling).toBe(root().querySelector(".sae-status"));
    expect(graph.querySelector("canvas")!.getAttribute("aria-label")).toBe("Audio pitch and intensity visualization");
  });

  it("gives the last edit's summary back once the graph is there (F-STA-01)", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Increased speed to x1.5." });
    graphButton().click();
    await analyzingShown();
    expect(root().querySelector(".sae-status")!.textContent).toBe("Analyzing...");
    runtime.receive(track("a.wav"));
    expect(root().querySelector(".sae-status")!.textContent).toBe("Increased speed to x1.5.");
  });

  it("the next graph is drawn by itself also when the one before lost its sound meanwhile (F-GRA-09)", async () => {
    const runtime = await loadRuntime();
    const fields = [{ ord: 0, files: ["a.wav"] }, { ord: 1, files: ["b.wav"] }];
    runtime.mount({ note: "n1", fields, test: true, graph: true } as unknown as MountData);
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(1));
    runtime.receive({ type: "source", note: "n1", ord: 0, files: [] });
    runtime.receive(track("a.wav"));
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(2));
    expect(analyzeCommands()[1]).toMatchObject({ ord: 1 });
  });

  it("a copy removed again while its graph is drawn or waits for it stops none of the next (SPEC C18)", async () => {
    const runtime = await loadRuntime();
    document.querySelector(".fields")!.insertAdjacentHTML("beforeend", '<div class="field-container" data-index="2"></div>');
    const fields = [0, 1, 2].map((ord) => ({ ord, files: [`${ord}.wav`] }));
    runtime.mount({ note: "n1", fields, test: true, graph: true } as unknown as MountData);
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(1));
    runtime.receive({ type: "source", note: "n1", ord: 1, files: [], html: "" });
    runtime.receive({ type: "source", note: "n1", ord: 0, files: [], html: "" });
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(2));
    expect(analyzeCommands()[1]).toMatchObject({ ord: 2 });
  });

  it("the sound changes while the user waits for Graph: the new one is analyzed", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true } as unknown as MountData);
    root().querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!.click();
    expect(analyzeCommands()).toHaveLength(1);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["new.wav"] });
    runtime.receive(track("a.wav"));
    expect(analyzeCommands()).toHaveLength(2);
    runtime.receive(track("new.wav"));
    await vi.waitFor(() => expect(api().graph(0)).toMatchObject({ hasTrack: true }));
  });

  it("a toolbar without Graph or Play has a graph without their controls (F-GRA-03)", async () => {
    const runtime = await loadRuntime();
    const toolbar = [{ command: "slower", mode: "text" }] as MountData["toolbar"];
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, toolbar, graph: true } as unknown as MountData);
    await vi.waitFor(() => expect(analyzeCommands()).toHaveLength(1));
    runtime.receive(track("a.wav"));
    await vi.waitFor(() => expect(api().graph(0)).toMatchObject({ hasTrack: true }));
    expect(root().querySelector(".sae-graph-plot")).not.toBeNull();
    expect(root().querySelector(".sae-graph-settings")).toBeNull();
    expect(root().querySelector(".sae-graph-actions")).toBeNull();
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
    // The empty graph area stays, as in the original, and Redraw tries again (F-TB-07).
    expect(root().querySelector(".sae-graph")).not.toBeNull();
    expect(api().graph(0)).toMatchObject({ active: true, graphButtonLabel: "Redraw" });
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

describe("the graph's zoom", () => {
  const frame = () => new Promise<void>((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
  const view = (): number[] => {
    const state = api().graph(0) as unknown as { viewportStartMs: number; viewportEndMs: number };
    return [state.viewportStartMs, state.viewportEndMs];
  };
  const id = (name: string) => root().querySelector<HTMLElement>(`[data-testid="sae-${name}-0"]`)!;
  const plot = () => root().querySelector<HTMLElement>(".sae-graph-plot")!;
  const wheel = (init: WheelEventInit) => {
    const event = new WheelEvent("wheel", { bubbles: true, cancelable: true, ...init });
    plot().dispatchEvent(event);
    return event;
  };
  const key = (name: string) => {
    const event = new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true });
    plot().dispatchEvent(event);
    return event;
  };

  // A 4 s clip; in jsdom the plot is 600 logical px wide from x = 10, so 25 % of it is at clientX 160.
  async function drawn(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true });
    graphButton().click();
    runtime.receive(track("a.wav", { duration_ms: 4000 }));
    return runtime;
  }

  it("shows the whole clip first, with the zoom controls and no scroller", async () => {
    await drawn();
    expect(view()).toEqual([0, 4000]);
    expect(id("zoom-controls").hidden).toBe(false);
    expect(id("time-scrollbar").hidden).toBe(true);
    expect(["zoom-in", "zoom-out", "zoom-selection", "zoom-fit"].map((name) => id(name).tagName)).toEqual(["BUTTON", "BUTTON", "BUTTON", "BUTTON"]);
    expect(id("graph-action-rail").querySelectorAll("button").length).toBe(1); // the rail stays Play-only
  });

  it("keeps the zoom controls out of sight while there is no graph", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true });
    graphButton().click();
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(id("zoom-controls").hidden).toBe(true);
    runtime.receive(track("a.wav"));
    expect(id("zoom-controls").hidden).toBe(false);
  });

  it("zooms in around the cursor and out again, and fits the whole clip", async () => {
    await drawn();
    api().setCursor(0, 2000);
    id("zoom-in").click();
    expect(view()).toEqual([400, 3600]);
    expect(api().graph(0).xAxisLabels).toEqual(["0.40s", "2.00s", "3.60s"]);
    id("zoom-in").click();
    expect(view()[1] - view()[0]).toBe(2560);
    id("zoom-fit").click();
    expect(view()).toEqual([0, 4000]);
    id("zoom-in").click();
    id("zoom-out").click();
    expect(view()).toEqual([0, 4000]);
  });

  it("resets to the whole clip with a new analysis", async () => {
    const runtime = await drawn();
    api().setCursor(0, 2000);
    id("zoom-in").click();
    expect(view()[0]).toBeGreaterThan(0);
    runtime.receive(track("a.wav", { duration_ms: 4000 }));
    expect(view()).toEqual([0, 4000]);
  });

  it("zooms with Ctrl, Cmd or Alt and the wheel around the pointer, in one paint per frame", async () => {
    await drawn();
    await frame();
    const before = (api().graph(0).frames as { paints: number }).paints;
    const first = wheel({ ctrlKey: true, deltaY: -100, clientX: 160 });
    wheel({ metaKey: true, deltaY: -100, clientX: 160 });
    expect(first.defaultPrevented).toBe(true);
    await frame();
    const [start, end] = view();
    const factor = Math.exp(0.15) ** 2;
    expect(end - start).toBeCloseTo(4000 / factor, -1);
    expect((1000 - start) / (end - start)).toBeCloseTo(0.25, 1); // 25 % of the plot is 1000 ms of the clip
    expect((api().graph(0).frames as { paints: number }).paints).toBe(before + 1);
    wheel({ altKey: true, deltaY: 100, clientX: 160 });
    await frame();
    expect(view()[1] - view()[0]).toBeGreaterThan(end - start);
  });

  it("leaves a plain wheel to the page", async () => {
    await drawn();
    const event = wheel({ deltaY: -100, clientX: 160 });
    await frame();
    expect(event.defaultPrevented).toBe(false);
    expect(view()).toEqual([0, 4000]);
  });

  it("pans with Shift and the wheel or a mostly horizontal wheel, only when zoomed in", async () => {
    await drawn();
    expect(wheel({ shiftKey: true, deltaY: 100 }).defaultPrevented).toBe(false);
    api().setViewport(0, 400, 3600);
    const event = wheel({ shiftKey: true, deltaY: 100 });
    await frame();
    expect(event.defaultPrevented).toBe(true);
    expect(view()).toEqual([800, 4000]); // 100 · 3200 ms · 0.0015 = 480 ms, stopped at the end
    wheel({ deltaX: -100, deltaY: 10 });
    await frame();
    expect(view()).toEqual([320, 3520]);
  });

  it("zooms and pans with the keys of the focused graph", async () => {
    await drawn();
    expect(plot().tabIndex).toBe(0);
    expect(key("ArrowRight").defaultPrevented).toBe(false); // nothing to pan on the whole clip
    api().setCursor(0, 2000);
    expect(key("+").defaultPrevented).toBe(true);
    expect(view()).toEqual([400, 3600]);
    key("=");
    expect(view()[1] - view()[0]).toBe(2560);
    key("-");
    key("_");
    expect(view()).toEqual([0, 4000]);
    api().setViewport(0, 400, 3600);
    key("ArrowRight");
    expect(view()).toEqual([800, 4000]); // 20 % of 3200 ms is 640 ms, stopped at the end
    key("ArrowLeft");
    expect(view()).toEqual([160, 3360]);
    key("0");
    expect(view()).toEqual([0, 4000]);
    expect(key("x").defaultPrevented).toBe(false);
  });

  it("shows the scroller while zoomed in; scrolling pans, and the end snaps to the clip's end", async () => {
    await drawn();
    api().setViewport(0, 0, 2000);
    await frame();
    const scroller = id("time-scrollbar-scroll");
    expect(id("time-scrollbar").hidden).toBe(false);
    expect((scroller.firstElementChild as HTMLElement).style.width).toBe("200%");
    Object.defineProperty(scroller, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(scroller, "scrollWidth", { value: 1000, configurable: true });
    scroller.scrollLeft = 250;
    scroller.dispatchEvent(new Event("scroll"));
    expect(view()).toEqual([1000, 3000]);
    scroller.scrollLeft = 499; // within 2 px of the end
    scroller.dispatchEvent(new Event("scroll"));
    expect(view()).toEqual([2000, 4000]);
    id("zoom-fit").click();
    await frame();
    expect(id("time-scrollbar").hidden).toBe(true);
  });

  it("hides the cursor and its flag outside the view, and brings them back", async () => {
    await drawn();
    const flag = () => root().querySelector<HTMLElement>(".sae-graph-flag")!;
    api().setViewport(0, 0, 2000);
    api().setCursor(0, 1000);
    expect(api().graph(0)).toMatchObject({ cursorVisible: true, cursorMs: 1000 });
    expect(flag().hidden).toBe(false);
    api().setViewport(0, 2000, 4000);
    expect(api().graph(0)).toMatchObject({ cursorVisible: false, cursorMs: 1000 });
    expect(flag().hidden).toBe(true);
    api().setViewport(0, 0, 2000);
    expect(api().graph(0)).toMatchObject({ cursorVisible: true, cursorMs: 1000 });
  });

  it("puts a click at the time under it in the zoomed view", async () => {
    await drawn();
    api().setViewport(0, 1000, 3000);
    const hit = (api() as unknown as { setCursorAtClientX(ord: number, x: number): { cursorMs: number } }).setCursorAtClientX(0, 310);
    expect(hit.cursorMs).toBeCloseTo(2000, 0); // the middle of the plot is the middle of the view
  });

  it("disables Zoom to selection with its reason while nothing is selected", async () => {
    await drawn();
    const button = id("zoom-selection");
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect(button.title).toBe("Zoom to selection\n\nSelect part of the graph before zooming to a selection.");
    button.click();
    expect(view()).toEqual([0, 4000]);
  });

  describe("selection", () => {
    type Sel = { selection: { startMs: number; endMs: number } | null; draft: { startMs: number; endMs: number } | null; cursorMs: number };
    const state = () => api().graph(0) as unknown as Sel;
    const at = (ratio: number) => 10 + 600 * ratio; // the plot is 600 px wide from x = 10
    const pointer = (type: string, ratio: number, init: PointerEventInit = {}) => {
      const target = type === "pointerdown" ? plot() : window;
      target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: at(ratio), ...init }));
    };

    it("starts as the whole clip, with a handle at each end", async () => {
      await drawn();
      expect(state().selection).toEqual({ startMs: 0, endMs: 4000 });
    });

    it("a selection drawn on the longer file before is cut to the new one", async () => {
      const runtime = await drawn();
      const marks = runtime as unknown as { fields: Map<number, FieldControls>; mark(field: FieldControls): Mark };
      const edited = (filename: string, selection: { startMs: number; endMs: number }) => {
        runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename, html: "", text: "" });
        marks.mark(marks.fields.get(0)!).selection = selection; // the graph of the file before is still there
        runtime.receive(track(filename, { duration_ms: 3000 }));
        return state().selection;
      };
      expect(edited("a2.wav", { startMs: 2000, endMs: 3900 })).toEqual({ startMs: 2000, endMs: 3000 });
      expect(edited("a3.wav", { startMs: 3200, endMs: 3900 })).toBeNull();
    });

    it("a Shift-drag shows a draft, then selects it and moves the cursor to its start", async () => {
      await drawn();
      pointer("pointerdown", 0.25, { shiftKey: true });
      expect(state().draft).toBeNull(); // pressing alone changes nothing
      pointer("pointermove", 0.75, { shiftKey: true });
      expect(state().draft).toMatchObject({ startMs: 1000, endMs: 3000 });
      expect(state().selection).toEqual({ startMs: 0, endMs: 4000 });
      pointer("pointerup", 0.75, { shiftKey: true });
      expect(state().draft).toBeNull();
      expect(state()).toMatchObject({ selection: { startMs: 1000, endMs: 3000 }, cursorMs: 1000 });
      expect(id("zoom-selection").getAttribute("aria-disabled")).toBe("false");
    });

    it("Escape drops a draft and a Shift-click clears the selection", async () => {
      await drawn();
      pointer("pointerdown", 0.25, { shiftKey: true });
      pointer("pointermove", 0.5, { shiftKey: true });
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
      expect(state()).toMatchObject({ draft: null, selection: { startMs: 0, endMs: 4000 } });
      pointer("pointerdown", 0.4, { shiftKey: true });
      pointer("pointerup", 0.4, { shiftKey: true });
      expect(state().selection).toBeNull();
      expect(id("zoom-selection").getAttribute("aria-disabled")).toBe("true");
    });

    it("a click outside the selection grows it, and a drag inside holds the cursor to it", async () => {
      await drawn();
      pointer("pointerdown", 0.25, { shiftKey: true });
      pointer("pointermove", 0.5, { shiftKey: true });
      pointer("pointerup", 0.5, { shiftKey: true });
      pointer("pointerdown", 0.75);
      pointer("pointerup", 0.75);
      expect(state()).toMatchObject({ selection: { startMs: 1000, endMs: 3000 }, cursorMs: 3000 });
      pointer("pointerdown", 0.5);
      pointer("pointermove", 0.1);
      pointer("pointerup", 0.1);
      expect(state()).toMatchObject({ selection: { startMs: 1000, endMs: 3000 }, cursorMs: 1000 });
    });
  });

  it("keeps the view inside the clip and at least 250 ms wide when asked for more", async () => {
    await drawn();
    api().setViewport(0, -500, 99999);
    expect(view()).toEqual([0, 4000]);
    api().setViewport(0, 1000, 1010);
    expect(view()[1] - view()[0]).toBe(250);
  });
});

describe("the selection toolbar (F-TB-18, F-OPS-21)", () => {
  const settled = () => new Promise<void>((resolve) => requestAnimationFrame(() => setTimeout(resolve, 5)));
  const plot = () => root().querySelector<HTMLElement>(".sae-graph-plot")!;
  const bar = () => root().querySelector<HTMLElement>(".sae-selection-toolbar");
  const deleteButton = (name: "copy-selection" | "delete-selection" | "delete-rest") => root().querySelector<HTMLButtonElement>(`[data-sae-command="${name}"]`)!;
  const regionCommands = () =>
    sent.map((message) => JSON.parse(message.slice("snappy:".length)) as Record<string, unknown>).filter((command) => command.cmd === "region");
  const pointer = (target: EventTarget, type: string, clientX: number) =>
    target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, shiftKey: true, clientX }));

  // A 4 s clip; in jsdom the plot is 600 logical px wide from x = 10, so 25 % of it is at clientX 160.
  function select(from: number, to: number): void {
    pointer(plot(), "pointerdown", 10 + 600 * from);
    pointer(window, "pointermove", 10 + 600 * to);
  }
  const release = (at: number) => pointer(window, "pointerup", 10 + 600 * at);

  async function drawn(toolbar?: ToolbarButton[]): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, toolbar });
    graphButton().click();
    runtime.receive(track("a.wav", { duration_ms: 4000 }));
    await settled();
    return runtime;
  }

  it("shows only Play while the whole clip is selected, and the delete buttons for a part of it", async () => {
    await drawn();
    expect(bar()!.hidden).toBe(false);
    expect(bar()!.querySelectorAll('[data-sae-command="play"]').length).toBe(1);
    expect([deleteButton("delete-selection").hidden, deleteButton("delete-rest").hidden]).toEqual([true, true]);
    select(0.25, 0.5);
    expect(bar()!.hidden).toBe(true); // out of the way while the selection is being dragged
    release(0.5);
    expect(bar()!.hidden).toBe(false);
    expect([deleteButton("delete-selection").hidden, deleteButton("delete-rest").hidden]).toEqual([false, false]);
  });

  it("disappears when a Shift-click clears the selection", async () => {
    await drawn();
    select(0.5, 0.5);
    release(0.5);
    expect(bar()!.hidden).toBe(true);
  });

  it("asks Python to cut the selection, or everything else, out of the file it was made on", async () => {
    const runtime = await drawn();
    select(0.25, 0.5);
    release(0.5);
    deleteButton("delete-selection").click();
    expect(root().querySelector(".sae-status")!.textContent).toBe("Deleting region...");
    expect(root().dataset.busy).toBe("true");
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "No." });
    deleteButton("delete-rest").click();
    expect(root().querySelector(".sae-status")!.textContent).toBe("Deleting rest...");
    const cut = { cmd: "region", note: "n1", ord: 0, file: 0, source: "a.wav", start_ms: 1000, end_ms: 2000 };
    expect(regionCommands()).toEqual([
      { ...cut, keep: false },
      { ...cut, keep: true },
    ]);
  });

  it("asks Python for the selection as a further file, and goes on with this one (SPEC C14)", async () => {
    const runtime = await drawn();
    select(0.25, 0.5);
    release(0.5);
    deleteButton("copy-selection").click();
    expect(root().querySelector(".sae-status")!.textContent).toBe("Copying region...");
    expect(regionCommands()).toEqual([
      { cmd: "region", note: "n1", ord: 0, file: 0, source: "a.wav", start_ms: 1000, end_ms: 2000, keep: true, beside: true },
    ]);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["a.wav", "a2.wav"] });
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Copied." });
    expect(root().dataset.busy).toBeUndefined();
    expect(root().querySelector(".sae-status")!.textContent).toBe("Copied.");
    expect(api().graph(0)).toMatchObject({ selection: { startMs: 1000, endMs: 2000 } });
    expect(bar()!.hidden).toBe(false);
  });

  const menu = () => root().querySelector<HTMLElement>(".sae-menu");
  const items = () => Array.from(menu()!.querySelectorAll<HTMLElement>("[role^=menuitem]"), (node) => node.textContent);
  const choose = (text: string) => Array.from(menu()!.querySelectorAll<HTMLElement>("[role^=menuitem]")).find((node) => node.textContent === text)!.click();
  const names = (...fields: string[]) => ((window as { __snappyC?: object }).__snappyC = { names: fields });
  const rightClick = (at: number) => {
    const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: 10 + 600 * at });
    plot().dispatchEvent(event);
    return event.defaultPrevented;
  };

  it("copies the selection into the field picked beside Copy Region (SPEC C18)", async () => {
    names("Front", "Back", "Extra");
    await drawn();
    select(0.25, 0.5);
    release(0.5);
    bar()!.querySelector<HTMLButtonElement>('[data-sae-menu="copy-selection"]')!.click();
    expect(items()).toEqual(["Back", "Extra"]);
    choose("Extra");
    expect(menu()).toBeNull();
    expect(regionCommands()).toEqual([
      { cmd: "region", note: "n1", ord: 0, file: 0, source: "a.wav", start_ms: 1000, end_ms: 2000, keep: true, beside: true, to: 2 },
    ]);
  });

  it("has a menu of its own for a right-click on the selection, and leaves any other to the browser (SPEC C18)", async () => {
    names("Front", "Back");
    const runtime = await drawn();
    expect(rightClick(0.5)).toBe(true);
    expect(items()).toEqual(["Play selection", "Copy to field..."]); // the whole clip is selected
    menu()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect([menu(), root().querySelector(".sae-menu-anchor")]).toEqual([null, null]);
    select(0.25, 0.5);
    release(0.5);
    expect([rightClick(0.75), menu()]).toEqual([false, null]);
    expect(rightClick(0.3)).toBe(true);
    expect(items()).toEqual(["Play selection", "Copy Region", "Copy to field...", "Delete Region", "Delete the rest"]);
    choose("Copy to field...");
    expect(items()).toEqual(["Back"]);
    choose("Back");
    expect(regionCommands()).toEqual([expect.objectContaining({ keep: true, beside: true, to: 1 })]);
    expect(rightClick(0.3)).toBe(false); // busy
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Copied." });
    rightClick(0.3);
    choose("Delete the rest");
    expect(regionCommands()[1]).toMatchObject({ keep: true, start_ms: 1000 });
    expect(regionCommands()[1]).not.toHaveProperty("beside");
  });

  it("plays and pauses with Space once the graph was clicked, but not in a review (SPEC C20)", async () => {
    const played = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    await drawn();
    const playing = () => bar()!.querySelector('[data-sae-command="play"]')!.getAttribute("aria-label");
    const space = () => plot().dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true, cancelable: true }));
    expect(space()).toBe(false); // taken: the page does not scroll
    expect([playing(), played.mock.calls.length]).toEqual(["Pause", 1]);
    space();
    expect(playing()).toBe("Play");
    root().previousElementSibling!.className = "";
    expect(space()).toBe(true);
    expect(playing()).toBe("Play");
  });

  it("deletes the selection with Backspace only while the graph itself has the focus", async () => {
    await drawn();
    const press = (target: HTMLElement) => {
      const event = new KeyboardEvent("keydown", { key: "Backspace", bubbles: true, cancelable: true });
      target.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(press(plot())).toBe(false); // the whole clip is selected: nothing to delete
    select(0.25, 0.5);
    release(0.5);
    expect(press(root().querySelector<HTMLElement>(".sae-selection-handle")!)).toBe(false);
    expect(regionCommands()).toEqual([]);
    expect(press(plot())).toBe(true);
    expect(regionCommands()).toEqual([expect.objectContaining({ keep: false, start_ms: 1000, end_ms: 2000 })]);
  });

  it("previews on the graph what a delete button would take away", async () => {
    await drawn();
    select(0.25, 0.5);
    release(0.5);
    const over = (name: "delete-selection" | "delete-rest", type: string) => deleteButton(name).dispatchEvent(new MouseEvent(type, { bubbles: false }));
    over("delete-selection", "mouseenter");
    expect(plot().dataset.preview).toBe("region");
    over("delete-selection", "mouseleave");
    expect(plot().dataset.preview).toBeUndefined();
    over("delete-rest", "mouseenter");
    expect(plot().dataset.preview).toBe("rest");
    deleteButton("delete-rest").click(); // the button goes away under the pointer, which then sends no mouseleave
    expect(plot().dataset.preview).toBeUndefined();
  });

  it("starts no selection or cursor drag on the plot under it", async () => {
    await drawn();
    pointer(bar()!, "pointerdown", 160);
    pointer(window, "pointermove", 310);
    expect(api().graph(0)).toMatchObject({ draft: null, cursorMs: 0 });
  });

  it("has the delete buttons the settings show, as icon or text, and none of them in the main toolbar", async () => {
    await drawn([
      { command: "play", mode: "icon" },
      { command: "graph", mode: "text" },
      { command: "delete-rest", mode: "text" },
    ]);
    expect(deleteButton("delete-selection")).toBeNull();
    expect(deleteButton("delete-rest").textContent).toBe("Delete the rest");
    expect(root().querySelectorAll('[data-sae-command="delete-rest"]').length).toBe(1);
    expect(deleteButton("delete-rest").closest(".sae-selection-toolbar")).not.toBeNull();
  });
});

describe("the graph's focus ring", () => {
  it("shows for the keyboard, not after a click, as Chromium would when the user typed before", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true });
    graphButton().click();
    runtime.receive(track("a.wav"));
    const plot = root().querySelector<HTMLElement>(".sae-graph-plot")!;
    plot.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true, clientX: 100 }));
    window.dispatchEvent(new MouseEvent("pointerup", { clientX: 100 }));
    expect(document.activeElement).toBe(plot);
    expect(plot.classList.contains("sae-clicked")).toBe(true);
    plot.blur();
    plot.focus();
    expect(plot.classList.contains("sae-clicked")).toBe(false);
  });
});

describe("the marker strip and the shift buttons (F-GRA-07, F-CHO-01)", () => {
  const settled = () => new Promise<void>((resolve) => requestAnimationFrame(() => setTimeout(resolve, 5)));
  const plot = () => root().querySelector<HTMLElement>(".sae-graph-plot")!;
  const strip = () => root().querySelector<HTMLElement>(".sae-marker-strip");
  const shift = (edge: string, direction: string) => root().querySelector<HTMLButtonElement>(`[data-testid="sae-selection-shift-${edge}-${direction}-0"]`)!;
  const shown = () => ["start-previous", "start-next", "end-previous", "end-next"].filter((name) => !shift(...(name.split("-") as [string, string])).hidden);
  const unavailable = (edge: string, direction: string) => shift(edge, direction).getAttribute("aria-disabled") === "true";
  const pointer = (target: EventTarget, type: string, clientX: number, shiftKey = false) =>
    target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, shiftKey, clientX }));
  const state = () => api().graph(0) as unknown as { markersMs: number[]; selection: { startMs: number; endMs: number }; cursorMs: number };

  // A 4 s clip; in jsdom the plot is 600 logical px wide from x = 10, so 1 s is at clientX 160.
  const at = (ms: number) => 10 + (600 * ms) / 4000;
  function select(from: number, to: number): void {
    pointer(plot(), "pointerdown", at(from), true);
    pointer(window, "pointermove", at(to), true);
    pointer(window, "pointerup", at(to), true);
  }

  afterEach(() => void vi.restoreAllMocks());

  async function drawn(markers?: number, toolbar?: ToolbarButton[]): Promise<Runtime> {
    vi.spyOn(window.HTMLElement.prototype, "clientWidth", "get").mockReturnValue(620); // jsdom lays nothing out
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, markers, shift: markers !== undefined, ...(toolbar && { toolbar }) });
    graphButton().click();
    runtime.receive(track("a.wav", { duration_ms: 4000 }));
    await settled();
    return runtime;
  }

  it("places a marker every so many ms from the start, none at the end", () => {
    expect(defaultMarkers(2000, 500)).toEqual([0, 500, 1000, 1500]);
    expect(defaultMarkers(2001, 500)).toEqual([0, 500, 1000, 1500, 2000]);
  });

  it("takes away a marker within 35 ms, or else adds one in its place", () => {
    expect(toggleMarker([0, 500, 1000], 535)).toEqual([0, 1000]);
    expect(toggleMarker([0, 500, 1000], 536)).toEqual([0, 500, 536, 1000]);
  });

  it("moves an edge to the nearest marker, or says why it can't", () => {
    const markers = [0, 500, 520, 1000];
    expect(shiftEdge({ startMs: 500, endMs: 1000 }, "start", "previous", markers)).toEqual({ startMs: 0, endMs: 1000 });
    expect(shiftEdge({ startMs: 0, endMs: 510 }, "end", "next", markers)).toEqual({ startMs: 0, endMs: 520 });
    expect(shiftEdge({ startMs: 0, endMs: 1000 }, "start", "previous", markers)).toBe("No earlier marker is available.");
    expect(shiftEdge({ startMs: 0, endMs: 1000 }, "end", "next", markers)).toBe("No later marker is available.");
    expect(shiftEdge({ startMs: 0, endMs: 500 }, "end", "previous", markers)).toBe("That marker would cross the other selection edge.");
    expect(shiftEdge({ startMs: 480, endMs: 900 }, "end", "previous", markers)).toBe("That marker would make the selection too short.");
    expect(shiftEdge({ startMs: 470, endMs: 900 }, "end", "previous", markers)).toEqual({ startMs: 470, endMs: 520 });
  });

  it("is not there while the setting is off and the toolbar has no Back and Forward", async () => {
    await drawn(undefined, [{ command: "play", mode: "text" }, { command: "graph", mode: "text" }]);
    expect(strip()).toBeNull();
    expect(root().querySelector(".sae-shift")).toBeNull();
    expect(state().markersMs).toEqual([]);
  });

  it("shows the strip, and a click on it adds or removes a marker without moving the cursor or the selection", async () => {
    await drawn(1000);
    expect(strip()!.hidden).toBe(false);
    expect(state().markersMs).toEqual([0, 1000, 2000, 3000]);
    pointer(strip()!, "pointerdown", at(1500));
    expect(state().markersMs).toEqual([0, 1000, 1500, 2000, 3000]);
    pointer(strip()!, "pointerdown", at(2000));
    expect(state().markersMs).toEqual([0, 1000, 1500, 3000]);
    expect(state()).toMatchObject({ cursorMs: 0, selection: { startMs: 0, endMs: 4000 } });
  });

  it("moves the selection's edges from marker to marker, and says on the button why one can't", async () => {
    await drawn(1000);
    select(1000, 2500);
    expect(shown()).toEqual(["start-previous", "start-next", "end-previous", "end-next"]);
    shift("end", "next").click();
    expect(state().selection).toEqual({ startMs: 1000, endMs: 3000 });
    shift("start", "next").click();
    expect(state()).toMatchObject({ selection: { startMs: 2000, endMs: 3000 }, cursorMs: 2000 });
    expect([unavailable("end", "previous"), unavailable("end", "next"), unavailable("start", "previous")]).toEqual([true, true, false]);
    expect(shift("end", "next").title).toBe("Move selection end to next marker\n\nNo later marker is available.");
    shift("end", "next").click();
    expect(state().selection).toEqual({ startMs: 2000, endMs: 3000 });
  });

  it("hides the two inner buttons on a narrow selection, and all four while one is dragged", async () => {
    await drawn(1000);
    select(1000, 1300);
    expect(shown()).toEqual(["start-previous", "end-next"]);
    pointer(plot(), "pointerdown", at(1000), true);
    pointer(window, "pointermove", at(3000), true);
    expect(shown()).toEqual([]);
    pointer(window, "pointerup", at(3000), true);
    expect(shown().length).toBe(4);
  });

  it("starts over with the default markers for another file and on Redraw", async () => {
    const runtime = await drawn(1000);
    pointer(strip()!, "pointerdown", at(1500));
    graphButton().click();
    runtime.receive(track("a.wav", { duration_ms: 4000 }));
    expect(state().markersMs).toEqual([0, 1000, 2000, 3000]);
  });

  it("stays available after an operation unlocks the toolbar only where a marker is", async () => {
    const runtime = await drawn(1000);
    select(1000, 2500);
    shift("end", "next").click();
    root().querySelector<HTMLButtonElement>('[data-sae-command="delete-selection"]')!.click();
    expect(shift("start", "previous").disabled).toBe(true);
    pointer(strip()!, "pointerdown", at(1500));
    expect(state().markersMs).toEqual([0, 1000, 2000, 3000]);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "No." });
    expect([shift("start", "previous").disabled, unavailable("start", "previous"), unavailable("end", "next")]).toEqual([false, false, true]);
  });
});

describe("Back, Forward and auto-advance (F-CHO-02..04)", () => {
  const settled = () => new Promise<void>((resolve) => requestAnimationFrame(() => setTimeout(resolve, 5)));
  const step = (name: "back" | "forward") => root().querySelector<HTMLButtonElement>(`[data-sae-command="chorusing-${name}"]`)!;
  const strip = () => root().querySelector<HTMLElement>(".sae-marker-strip")!;
  const state = () => api().graph(0) as unknown as { markersMs: number[]; selection: { startMs: number; endMs: number } | null; cursorMs: number; passes: number };
  const start = () => state().selection!.startMs;
  const enabled = () => [!step("back").disabled, !step("forward").disabled];
  const audio = () => (window as unknown as { __snappyTest: { audio(ord: number): HTMLAudioElement } }).__snappyTest.audio(0);
  const pointer = (target: EventTarget, type: string, clientX: number, shiftKey = false) =>
    target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, shiftKey, clientX }));
  const at = (ms: number) => 10 + (600 * ms) / 2000; // a 2 s clip on 600 px
  const TOOLBAR = ["play", "graph", "chorusing-back", "chorusing-forward"];

  function select(from: number, to: number): void {
    const plot = root().querySelector<HTMLElement>(".sae-graph-plot")!;
    pointer(plot, "pointerdown", at(from), true);
    pointer(window, "pointermove", at(to), true);
    pointer(window, "pointerup", at(to), true);
  }

  /** The audio reaches the selection's end; the next pass, if any, starts at once. */
  async function pass(): Promise<void> {
    audio().dispatchEvent(new Event("ended"));
    await settled();
  }

  afterEach(() => void vi.restoreAllMocks());

  async function drawn(quick: Partial<QuickSettings> = {}, commands = TOOLBAR): Promise<Runtime> {
    vi.spyOn(window.HTMLElement.prototype, "clientWidth", "get").mockReturnValue(620);
    const runtime = await loadRuntime();
    const toolbar = commands.map((command) => ({ command, mode: "icon" }));
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, markers: 500, toolbar, quick } as unknown as MountData);
    graphButton().click();
    runtime.receive(track("a.wav", { duration_ms: 2000 }));
    await settled();
    return runtime;
  }
  const advancing = (of: number) => ({ chorusing_auto_advance_by_default: true, chorusing_auto_advance_repeats: of });

  it("both buttons sit in a Markers panel and wait for a graph", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }], test: true, markers: 500 } as MountData);
    const panel = root().querySelector<HTMLElement>(".sae-panel")!;
    expect([panel.getAttribute("role"), panel.getAttribute("aria-label"), panel.firstElementChild!.textContent]).toEqual(["group", "Markers", "Markers"]);
    expect(Array.from(panel.querySelectorAll("button"), (node) => node.textContent)).toEqual(["Back", "Forward"]);
    expect(enabled()).toEqual([false, false]);
  });

  it("Back takes the last marker first, then the ones before it, up to the whole clip; Forward returns", async () => {
    await drawn();
    expect(state().markersMs).toEqual([0, 500, 1000, 1500]);
    expect(enabled()).toEqual([true, false]);
    const seen = [];
    for (let presses = 0; presses < 4; presses += 1) {
      step("back").click();
      seen.push(state().selection);
    }
    expect(seen).toEqual([1500, 1000, 500, 0].map((startMs) => ({ startMs, endMs: 2000 })));
    expect(enabled()).toEqual([false, true]);
    step("forward").click();
    expect(start()).toBe(500);
    expect(enabled()).toEqual([true, true]);
  });

  it("they follow the user's own selection, keep its end, and never pass it", async () => {
    await drawn();
    select(600, 1200);
    step("forward").click();
    expect(state().selection).toEqual({ startMs: 1000, endMs: 1200 });
    expect(enabled()).toEqual([true, false]);
    select(0, 2000);
    expect(enabled()).toEqual([true, false]); // the whole clip, selected by hand: Back starts at the last marker
    step("back").click();
    expect(start()).toBe(1500);
  });

  it("a marker taken away or added at once changes where they go", async () => {
    await drawn();
    step("back").click();
    pointer(strip(), "pointerdown", at(1250));
    expect(state().markersMs).toEqual([0, 500, 1000, 1250, 1500]);
    step("back").click();
    expect(start()).toBe(1250);
    for (const ms of [0, 500, 1000]) pointer(strip(), "pointerdown", at(ms));
    expect(enabled()).toEqual([false, true]);
  });

  it("the cursor stays, and Play plays the new selection from its start", async () => {
    await drawn();
    api().setCursor(0, 1700);
    step("back").click();
    step("back").click();
    expect(state().cursorMs).toBe(1700);
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    expect(audio().currentTime).toBe(1);
    step("back").click(); // while it plays, it goes on from the new start
    expect(audio().currentTime).toBe(0.5);
  });

  it("the lock disables them, and the end of the lock only what the markers allow", async () => {
    const runtime = await drawn();
    graphButton().click();
    await analyzingShown();
    expect(enabled()).toEqual([false, false]);
    runtime.receive(track("a.wav", { duration_ms: 2000 }));
    await settled();
    expect(enabled()).toEqual([true, false]);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["b.wav"] } as never);
    expect(enabled()).toEqual([false, false]); // no graph of the new file yet
  });

  it("the marker strip needs both buttons; one alone has no panel and still works", async () => {
    await drawn({}, ["play", "graph", "chorusing-back"]);
    expect(root().querySelector(".sae-panel")).toBeNull();
    expect(strip()).toBeNull();
    expect(root().querySelector(".sae-shift")).toBeNull();
    step("back").click();
    expect(start()).toBe(1500);
  });

  it("auto-advance needs none of the marker buttons (F-CHO-04)", async () => {
    await drawn(advancing(1), ["play", "graph"]);
    select(1500, 2000);
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    await pass();
    expect(start()).toBe(1000);
  });

  it("without a selection each pass starts where Play began (F-PLY-02)", async () => {
    await drawn();
    api().setCursor(0, 800);
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    await pass();
    expect(audio().currentTime).toBe(0.8);
  });

  it("auto-advance moves a repeated selection back after its passes and stops after the whole clip's", async () => {
    await drawn(advancing(2));
    step("back").click();
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    const seen: Array<[number, number]> = [];
    for (let passes = 0; passes < 7; passes += 1) {
      await pass();
      seen.push([start(), state().passes]);
    }
    expect(seen).toEqual([[1500, 1], [1000, 0], [1000, 1], [500, 0], [500, 1], [0, 0], [0, 1]]);
    expect(audio().currentTime).toBe(0);
    const button = root().querySelector('[data-sae-command="play"]')!;
    expect(button.getAttribute("aria-label")).toBe("Pause");
    await pass();
    expect(button.getAttribute("aria-label")).toBe("Play");
  });

  it("moving by hand counts the passes anew, editing markers does not", async () => {
    await drawn(advancing(2));
    step("back").click();
    root().querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    await pass();
    step("back").click();
    expect([start(), state().passes]).toEqual([1000, 0]);
    await pass();
    pointer(strip(), "pointerdown", at(750));
    expect(state().passes).toBe(1);
    await pass();
    expect([start(), state().passes]).toEqual([750, 0]);
  });

  it("the Play menu sets it for the field, only with Repeat, and saves it", async () => {
    await drawn();
    root().querySelector<HTMLButtonElement>('[data-sae-menu="play"]')!.click();
    const control = (name: string) => root().querySelector<HTMLInputElement>(`[data-testid="sae-split-0-play-${name}"]`)!;
    const advance = control("auto-advance");
    const after = control("auto-advance-repeats");
    expect([advance.checked, after.value, advance.disabled]).toEqual([false, "3", false]);
    expect(after.disabled).toBe(true); // it counts for auto-advance only
    advance.click();
    expect(after.disabled).toBe(false);
    after.value = "99";
    after.dispatchEvent(new Event("change", { bubbles: true }));
    expect(after.value).toBe("20");
    const saved = () => {
      control("save-default").click();
      return JSON.parse(sent[sent.length - 1].slice("snappy:".length)).values;
    };
    expect(saved()).toMatchObject({ chorusing_auto_advance_by_default: true, chorusing_auto_advance_repeats: 20 });
    control("repeat").click();
    expect([advance.checked, advance.disabled, after.disabled]).toEqual([false, true, true]);
    expect(saved()).toMatchObject({ repeat_playback_by_default: false, chorusing_auto_advance_by_default: false });
    control("repeat").click();
    expect([advance.checked, after.disabled]).toEqual([true, false]);
    advance.click();
    expect(after.disabled).toBe(true);
  });
});

describe("graphs that draw by themselves (F-GRA-09)", () => {
  const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
  const asked = () => analyzeCommands().map((command) => command.ord);
  const status = (ord: number) => root(ord).querySelector(".sae-status")!.textContent;
  const reply = (ord: number, filename: string) => track(filename, { ord });

  async function mounted(note = "n1", graph: boolean | undefined = true, runtime?: Runtime): Promise<Runtime> {
    runtime ??= await loadRuntime();
    runtime.mount({ note, fields: [{ ord: 0, files: ["a.wav"] }, { ord: 1, files: ["b.wav"] }], test: true, graph });
    return runtime;
  }

  it("asks for one field after another, and draws each without a click", async () => {
    const runtime = await mounted();
    await wait(60);
    expect(asked()).toEqual([0]);
    runtime.receive(reply(0, "a.wav"));
    expect(asked()).toEqual([0, 1]);
    runtime.receive(reply(1, "b.wav"));
    for (const ord of [0, 1]) expect(api().graph(ord)).toMatchObject({ active: true, hasTrack: true, graphButtonLabel: "Redraw" });
    expect(asked()).toEqual([0, 1]);
  });

  it("does nothing while the setting is off", async () => {
    await mounted("n1", false);
    await wait(60);
    expect(asked()).toEqual([]);
  });

  it("costs a note that is only passed by nothing", async () => {
    const runtime = await loadRuntime();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] }); // a slow machine's 20 ms can be 60
    try {
      await mounted("n1", true, runtime);
      vi.advanceTimersByTime(20);
      await mounted("n2", true, runtime);
      vi.advanceTimersByTime(40);
      expect(asked()).toEqual([]);
      vi.advanceTimersByTime(30);
      expect(analyzeCommands().map((command) => command.note)).toEqual(["n2"]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows that a long clip is being analyzed, but keeps the toolbar usable and the audio playing", async () => {
    const runtime = await mounted();
    root(1).querySelector<HTMLButtonElement>('[data-sae-command="play"]')!.click();
    await vi.waitFor(() => expect(status(0)).toBe("Analyzing..."));
    expect(root(0).querySelector(".sae-graph")).not.toBeNull();
    expect(api().graph(0)).toMatchObject({ allButtonsDisabled: false, hasTrack: false });
    expect((api() as unknown as { playback(ord: number): { state: string } }).playback(1).state).toBe("playing");
    runtime.receive(reply(0, "a.wav"));
    expect(status(0)).toBe("");
  });

  it("lets an operation of the user's go first, and goes on when it ends, with the new file and the operation's status", async () => {
    const runtime = await mounted();
    await wait(60);
    root(0).querySelector<HTMLButtonElement>('[data-sae-command="faster"]')!.click();
    runtime.receive(reply(0, "a.wav"));
    expect(asked()).toEqual([0]);
    expect([root(0).dataset.busy, status(0)]).toEqual(["true", "Processing..."]); // the graph does not end the edit's lock
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a2.wav", text: "Done." });
    expect(analyzeCommands().map((command) => [command.ord])).toEqual([[0], [1], [0]]);
    runtime.receive(reply(1, "b.wav"));
    runtime.receive(reply(0, "a2.wav"));
    expect([status(0), api().graph(0).sourceFilename, api().graph(1).sourceFilename]).toEqual(["Done.", "a2.wav", "b.wav"]);
  });

  it("goes on with the next field when one can't be analyzed", async () => {
    const runtime = await mounted();
    await wait(90);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "No audio.", code: "AQE-GRAPH-001" });
    expect(api().graph(0)).toMatchObject({ active: true, hasTrack: false, graphButtonLabel: "Redraw" });
    expect(status(0)).toContain("No audio.");
    expect(asked()).toEqual([0, 1]);
  });
});
