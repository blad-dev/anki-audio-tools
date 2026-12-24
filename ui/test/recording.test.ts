// Recording the user's voice over the graph: the Record / Play yours panel, the countdown, the running timeline, the
// take's pitch line and its playback (F-REC-01, F-REC-03, F-TB-21..24, F-GRA-02).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_QUICK, unnamed, withDefaults } from "./defaults";
import type { MountData } from "../src/shared/contracts";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void };
type Take = { phase: string; startMs: number; endMs: number; pitchPaths: number; playback: string; src: string | null };
type Graph = Record<string, unknown> & { take: Take | null; status: string; cursorMs: number; durationMs: number; targetDurationMs: number };

const RECORDING = ["record-voice", "play-recording", "share-recording", "show-recording-file"];
let runtime: Runtime;
let sent: Array<Record<string, unknown>>;
let frames: Array<() => void>;
let now: number;

const page = () => (window as unknown as { __snappyTest: { graph(ord: number): Graph; setCursor(ord: number, ms: number): void } }).__snappyTest;
const graph = (ord = 0) => page().graph(ord);
const root = (ord = 0) => document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"]`)!;
const button = (command: string, ord = 0) => root(ord).querySelector<HTMLButtonElement>(`.sae-button[data-sae-command="${command}"]`)!;
const enabled = (ord = 0) => RECORDING.filter((command) => !button(command, ord).disabled);
const commands = (cmd: string) => sent.filter((command) => command.cmd === cmd);
const receive = (event: Record<string, unknown>) => runtime.receive({ note: "n1", ord: 0, ...event });

/** The clock moves on by ``ms`` and the page paints a frame. */
function pass(ms: number): void {
  now += ms;
  for (const frame of frames.splice(0)) frame();
}

function drawn(filename = "a.wav", ord = 0): void {
  root(ord).querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!.click();
  root(ord).querySelector<HTMLButtonElement>(`[data-testid="sae-redraw-go-${ord}"]`)?.click(); // yes, without the attempts
  receive({
    type: "graph", ord, file: 0, filename, duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300,
    times_ms: [0, 10, 20, 30], pitch_hz: [100, 150, 200, 300], intensity: [0, 0.5, 1, 0.5], decoder: "praat",
  });
}

const take = (extra: Record<string, unknown> = {}) =>
  receive({
    type: "take", filename: "a__aqe_voice_1.wav", duration_ms: 1600, pitch_min_hz: 80, pitch_max_hz: 250,
    times_ms: [0, 10, 20, 30, 40, 50], pitch_hz: [80, 90, null, 200, 250, null], ...extra,
  });

/** A finished take that starts at ``startMs``. */
function recorded(startMs = 900): void {
  page().setCursor(0, startMs);
  button("record-voice").click();
  receive({ type: "recording", state: "recording" });
  button("record-voice").click();
  receive({ type: "recording", state: "analyzing" });
  take();
}

async function mount(extra: Partial<MountData> = {}, lazy = true): Promise<void> {
  vi.resetModules();
  for (const name of ["__snappy", "__snappyLazy", "__snappyTest"]) delete (window as unknown as Record<string, unknown>)[name];
  document.head.querySelectorAll("script").forEach((node) => node.remove());
  if (lazy) await import("../src/editor/lazy");
  await import("../src/editor/test-api");
  await import("../src/editor/core");
  runtime = withDefaults((window as unknown as { __snappy: Runtime }).__snappy);
  runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }, { ord: 1, files: ["b.wav"] }], test: true, ...extra });
}

beforeEach(async () => {
  sent = [];
  frames = [];
  now = 1000;
  (window as unknown as { pycmd: (message: string) => void }).pycmd = (message) => sent.push(JSON.parse(unnamed(message).slice("snappy:".length)));
  document.body.innerHTML = '<div class="fields"><div class="field-container" data-index="0"></div><div class="field-container" data-index="1"></div></div>';
  vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockReturnValue(4);
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((frame) => frames.push(() => frame(now)));
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => void (frames[id - 1] = () => undefined));
  await mount();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("The Record / Play yours panel", () => {
  it("is one split group in a named panel, after the markers and before Pitch Hum", () => {
    const panel = button("record-voice").closest<HTMLElement>(".sae-panel")!;
    expect([panel.getAttribute("role"), panel.getAttribute("aria-label")]).toEqual(["group", "Record / Play yours"]);
    expect(panel.firstElementChild!.textContent).toBe("Record / Play yours");
    panel.dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect((panel.firstElementChild as HTMLElement).title).toBe("Record your voice for the current graph, then play, share, or show your latest recording.");
    const split = panel.querySelector<HTMLElement>(".sae-split")!;
    expect(Array.from(split.querySelectorAll("button"), (node) => node.dataset.saeCommand ?? node.dataset.saeMenu)).toEqual([...RECORDING, "record-voice"]);
    expect(RECORDING.map((command) => [button(command).textContent, button(command).title])).toEqual([
      ["Record", "Record your voice for this graph"],
      ["Play yours", "Play your latest recording"],
      ["Share yours", "Share your latest recording and copy the link to the clipboard"],
      ["Show yours", "Show your latest recording in its folder"],
    ]);
    const order = Array.from(root().querySelectorAll<HTMLElement>("[data-sae-command]"), (node) => node.dataset.saeCommand);
    expect(order.slice(order.indexOf("chorusing-forward"), order.indexOf("pitch-hum") + 1)).toEqual(["chorusing-forward", ...RECORDING, "pitch-hum"]);
  });

  it("Record is always ready, the others wait for a take", () => {
    expect(enabled()).toEqual(["record-voice"]);
    drawn();
    expect(enabled()).toEqual(["record-voice"]);
    expect(enabled(1)).toEqual(["record-voice"]);
    recorded();
    expect(enabled()).toEqual(RECORDING);
  });

  it("a take the page cannot play says so and stays usable", async () => {
    drawn();
    recorded();
    vi.mocked(window.HTMLMediaElement.prototype.play).mockRejectedValueOnce(new DOMException("gone", "NotSupportedError"));
    button("play-recording").click();
    await Promise.resolve();
    await Promise.resolve();
    expect(graph()).toMatchObject({ status: "Browser audio is unavailable.", take: { phase: "ready", playback: "stopped" } });
    expect(enabled()).toEqual(RECORDING);
  });

  it("Record is ready too when the menus arrive after the analysis", async () => {
    await mount({}, false);
    drawn();
    expect(enabled()).toEqual(["record-voice"]);
    const script = document.head.querySelector<HTMLScriptElement>("script")!;
    await import("../src/editor/lazy");
    script.dispatchEvent(new Event("load"));
    expect(enabled()).toEqual(["record-voice"]);
  });
});

describe("Stop just before the recording", () => {
  const key = (command: string) => (runtime as unknown as { key(command: string): void }).key(command);
  const analyzed = { type: "graph", ord: 1, file: 0, filename: "b.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300, times_ms: [0, 10], pitch_hz: [100, 300], intensity: [0, 1], decoder: "praat" };

  it("while the graph for it is drawn: it does not begin when the graph comes all the same", async () => {
    button("record-voice", 1).click();
    key("stop");
    expect(commands("stop")).toHaveLength(1);
    receive(analyzed);
    await new Promise((done) => setTimeout(done, 5));
    receive({ type: "status", ord: 1, kind: "info", text: "Stopped." });
    expect(commands("record")).toEqual([]);
    expect(root(1).dataset.busy).toBeUndefined();
  });

  it("whose word comes late, when it has begun: Python ends what has no Stop here any more", () => {
    drawn("b.wav", 1);
    button("record-voice", 1).click();
    receive({ type: "status", ord: 1, kind: "info", text: "Stopped." });
    receive({ type: "recording", ord: 1, state: "recording" });
    receive({ type: "recording", ord: 1, state: "recording", level: 0.5 });
    expect(commands("record-stop")).toEqual([{ cmd: "record-stop", note: "n1", ord: 1, drop: true }]);
  });
});

describe("Record without a graph (SPEC C42)", () => {
  const analyzed = (event: Record<string, unknown> = {}) =>
    receive({
      type: "graph", file: 0, filename: "a.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300,
      times_ms: [0, 10, 20, 30], pitch_hz: [100, 150, 200, 300], intensity: [0, 0.5, 1, 0.5], decoder: "praat", ...event,
    });

  for (const lazy of [true, false]) {
    it(`draws it and records then, ${lazy ? "with" : "before"} the menus`, async () => {
      if (!lazy) await mount({}, false);
      expect(enabled()).toEqual(["record-voice"]);
      button("record-voice").click();
      if (!lazy) {
        await import("../src/editor/lazy");
        document.head.querySelector("script")!.dispatchEvent(new Event("load"));
      }
      expect(commands("analyze")).toHaveLength(1);
      expect(commands("record")).toEqual([]);
      analyzed();
      await vi.waitFor(() => expect(commands("record")).toHaveLength(1));
      expect(graph().take!.phase).toBe("counting");
    });
  }

  it("records nothing when the graph could not be drawn", async () => {
    button("record-voice").click();
    receive({ type: "status", kind: "error", text: "no", code: "AQE-GRAPH-001" });
    await new Promise((done) => setTimeout(done, 30));
    drawn();
    await new Promise((done) => setTimeout(done, 30));
    expect(commands("record")).toEqual([]);
  });

  it("waits for the audio engine as the other buttons do", async () => {
    runtime.receive({ type: "engine", text: "Audio engine: downloading" });
    expect(enabled()).toEqual([]);
  });
});

describe("Recording (F-REC-01)", () => {
  beforeEach(() => drawn());

  it("records with the field's graph settings from the cursor, with only Stop left to press", () => {
    page().setCursor(0, 900);
    button("record-voice").click();
    expect(commands("record")).toEqual([
      { cmd: "record", note: "n1", ord: 0, file: 0, settings: { voice_range: "general", recording_condition: "auto", smoothness: "very_smooth", voice_lock: "balanced", connect_short_dropouts_ms: 240 } },
    ]);
    expect(document.querySelectorAll(".sae-controls :is(button:not(.sae-help),select,input):enabled")).toHaveLength(0);
    receive({ type: "recording", state: "recording" });
    expect(graph()).toMatchObject({ status: "Recording...", take: { phase: "recording", startMs: 900 } });
    const left = Array.from(document.querySelectorAll<HTMLElement>(".sae-controls :is(button:not(.sae-help),select,input):enabled"));
    expect(left).toEqual([button("record-voice")]);
    expect([left[0].textContent, left[0].title]).toEqual(["Stop", "Stop recording your voice"]);
  });

  it("the line runs from the cursor on, past the clip's end, and the timeline grows with it", () => {
    page().setCursor(0, 900);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    pass(50);
    expect(graph()).toMatchObject({ cursorMs: 950, durationMs: 1000 });
    pass(350);
    expect(graph()).toMatchObject({ cursorMs: 1300, durationMs: 1300, targetDurationMs: 1000 });
    expect(graph().viewportEndMs).toBe(1300);
    expect(graph().viewportStartMs).toBe(300);
    // The page's clock has fractions; the line must not vanish for the frames in which they are rounded down.
    pass(0.3);
    expect(root().querySelector<HTMLElement>(".sae-graph-cursor")!.hidden).toBe(false);
  });

  it("Stop asks Python once and waits for the analysis; the take is then on the graph", () => {
    page().setCursor(0, 900);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    pass(1700);
    button("record-voice").click();
    button("record-voice").click();
    expect(commands("record-stop")).toEqual([{ cmd: "record-stop", note: "n1", ord: 0 }]);
    expect(graph().status).toBe("Stopping recording...");
    expect(button("record-voice").disabled).toBe(true);
    receive({ type: "recording", state: "analyzing" });
    expect(graph().status).toBe("Analyzing...");
    expect(root().querySelector(".sae-status")!.classList.contains("sae-spin")).toBe(true);
    take();
    expect(graph()).toMatchObject({
      status: "Drag your line sideways if it does not start with the voice.",
      durationMs: 2500,
      targetDurationMs: 1000,
      viewportStartMs: 0,
      viewportEndMs: 2500,
      cursorMs: 900,
      yAxisLabels: ["300 Hz", "80 Hz"], // both voices share the axis
      take: { phase: "ready", startMs: 900, endMs: 2500, pitchPaths: 2, playback: "stopped", src: "a__aqe_voice_1.wav" },
    });
    expect(button("record-voice").textContent).toBe("Record");
    expect(button("slower").disabled).toBe(false);
  });

  it("shows how loud the microphone is, and says when it hears nothing (SPEC C23)", () => {
    const hear = (level: number) => receive({ type: "recording", state: "recording", level });
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    pass(1000);
    hear(0.1);
    expect(graph().status).toBe("Recording...");
    pass(1500);
    hear(0.1);
    expect(graph().status).toBe("Recording... The microphone hears nothing yet.");
    hear(0.7);
    expect(graph().status).toBe("Recording...");
    pass(3000);
    hear(0); // a pause between words
    expect(graph().status).toBe("Recording...");
    button("record-voice").click();
    hear(0.7); // one under way still
    expect(graph().status).toBe("Stopping recording...");
  });

  it("puts the take where its voice starts with the clip's, and Alt with an arrow moves it (SPEC C23)", () => {
    const voiced = (from: number) => ({ times_ms: [0, 1, 2, 3, 4, 5, 6, 7].map((index) => from + index * 10), pitch_hz: [100, 110, 120, 130, 140, 150, 160, 170] });
    root().querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!.click();
    receive({ type: "graph", file: 0, filename: "a.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300, intensity: [0, 0, 0, 0, 0, 0, 0, 0], decoder: "praat", ...voiced(400) });
    page().setCursor(0, 0);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    take({ duration_ms: 500, ...voiced(150) });
    expect(graph()).toMatchObject({ take: { startMs: 250, endMs: 750 }, status: "Drag your line sideways if it does not start with the voice." });
    const plot = root().querySelector<HTMLElement>('[data-testid="sae-graph-plot-0"]')!;
    plot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", altKey: true, bubbles: true }));
    expect(graph().take).toMatchObject({ startMs: 260, endMs: 760 });
    for (let press = 0; press < 80; press++) plot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", altKey: true, bubbles: true }));
    expect(graph().take!.startMs).toBe(790); // some of its voice stays on the timeline
  });

  describe("Several attempts (SPEC C24)", () => {
    const numbers = () => Array.from(root().querySelectorAll<HTMLButtonElement>(".sae-attempts [aria-pressed]"));
    const chosen = () => numbers().filter((node) => node.getAttribute("aria-pressed") === "true").map((node) => node.textContent);
    const attempt = (number: number) => numbers().find((node) => node.textContent === String(number))!;
    const named = () => void ((window as { __snappyC?: object }).__snappyC = { names: ["Front", "Back"] });
    const again = (number: number, extra: Record<string, unknown> = {}) => {
      button("record-voice").click();
      receive({ type: "recording", state: "recording" });
      take({ filename: `take${number}.wav`, ...extra });
    };

    it("each stays, the newest is meant, and a number chooses another", () => {
      page().setCursor(0, 100);
      again(1, { duration_ms: 500 });
      expect(chosen()).toEqual(["1"]);
      again(2, { duration_ms: 1400 });
      expect(chosen()).toEqual(["2"]);
      expect(graph()).toMatchObject({ durationMs: 1500, take: { attempt: 2, attempts: [1, 2], src: "take2.wav" } });
      attempt(1).click();
      expect(chosen()).toEqual(["1"]);
      expect(document.activeElement).toBe(attempt(1));
      // The other one is still drawn, so the timeline stays as long.
      expect(graph()).toMatchObject({ durationMs: 1500, take: { attempt: 1, endMs: 600, src: "take1.wav" } });
      button("show-recording-file").click();
      expect(commands("reveal")).toMatchObject([{ take: "take1.wav" }]);
    });

    it("one plays on as another when that is chosen", () => {
      again(1);
      again(2);
      button("play-recording").click();
      expect(graph().take).toMatchObject({ attempt: 2, playback: "playing" });
      attempt(1).click();
      expect(graph().take).toMatchObject({ attempt: 1, playback: "playing" });
      attempt(2).click();
      button("play-recording").click();
      attempt(1).click();
      expect(graph().take).toMatchObject({ attempt: 1, playback: "stopped" });
    });

    it("one can be removed; the next one is meant then, and the numbers stay", () => {
      again(1);
      again(2);
      again(3);
      attempt(2).click();
      root().querySelector<HTMLButtonElement>('[data-testid="sae-attempt-remove-0"]')!.click();
      expect(commands("remove-take")).toEqual([{ cmd: "remove-take", note: "n1", ord: 0, take: "take2.wav" }]);
      expect(graph().take).toMatchObject({ attempt: 3, attempts: [1, 3] });
      root().querySelector<HTMLButtonElement>('[data-testid="sae-attempt-remove-0"]')!.click();
      expect(chosen()).toEqual(["1"]);
      expect(graph().take).toMatchObject({ attempt: 1, attempts: [1] });
      again(2);
      expect(graph().take).toMatchObject({ attempt: 2, attempts: [1, 2] });
    });

    it("a recording that fails leaves those before it, and a new graph takes them all away", () => {
      again(1);
      again(2);
      button("record-voice").click();
      receive({ type: "recording", state: "recording" });
      expect(numbers().every((node) => node.disabled)).toBe(true);
      receive({ type: "status", kind: "error", text: "Unable to start audio input.", code: "AQE-RECORDING-001" });
      expect(graph().take).toMatchObject({ phase: "ready", attempt: 2, attempts: [1, 2] });
      expect(enabled()).toEqual(RECORDING);
      expect(numbers().some((node) => node.disabled)).toBe(false);
      drawn();
      expect(graph().take).toBeNull();
      expect(numbers()).toEqual([]);
    });

    it("goes into any field of the note, and is then the note's own (SPEC C33)", () => {
      named();
      again(1);
      again(2);
      attempt(1).click();
      root().querySelector<HTMLButtonElement>('[data-testid="sae-attempt-copy-0"]')!.click();
      const items = Array.from(root().querySelectorAll<HTMLElement>(".sae-menu [role=menuitem]"));
      expect(items.map((node) => node.textContent)).toEqual(["Front", "Back"]); // also the field it was recorded for
      items[1].click();
      expect(commands("copy-file")).toMatchObject([{ ord: 0, to: 1, take: "take1.wav" }]);
      expect(root().dataset.busy).toBe("true");
    });

    describe("Closeness (SPEC C35)", () => {
      const melody = (hz: (step: number) => number, from = 0) => ({ times_ms: Array.from({ length: 50 }, (_, step) => from + step * 10), pitch_hz: Array.from({ length: 50 }, (_, step) => hz(step)) });
      const wave = (step: number) => 150 + 40 * Math.sin(step / 8);
      const drawnMelody = () => {
        root().querySelector<HTMLButtonElement>('[data-sae-command="graph"]')!.click();
        receive({ type: "graph", file: 0, filename: "a.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300, intensity: Array(50).fill(0), decoder: "praat", ...melody(wave, 300) });
        page().setCursor(0, 0);
      };

      it("stands beside each attempt's number, and follows the line when it is dragged", () => {
        drawnMelody();
        again(1, { duration_ms: 500, ...melody(() => 150) });
        again(2, { duration_ms: 500, ...melody((step) => 2 * wave(step)) }); // an octave higher
        const [flat, same] = numbers();
        expect(same.textContent).toBe("2100 %");
        expect(same.title).toContain("its melody is 100 % like the speaker's");
        expect(Number(flat.querySelector("small")!.textContent!.replace(" %", ""))).toBeLessThan(50);
        expect(graph().take).toMatchObject({ startMs: 300, closeness: 100 });
        const plot = root().querySelector<HTMLElement>('[data-testid="sae-graph-plot-0"]')!;
        for (let press = 0; press < 45; press++) plot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", altKey: true, bubbles: true }));
        expect(graph().take).toMatchObject({ startMs: 750 });
        expect((graph().take as unknown as { closeness: number }).closeness).toBeLessThan(90);
        expect(numbers()[1].querySelector("small")!.textContent).toBe(`${(graph().take as unknown as { closeness: number }).closeness} %`);
      });
    });

    describe("Shortcuts (SPEC C31)", () => {
      const key = (command: string) => (runtime as unknown as { key(command: string): void }).key(command);

      it("record, stop, compare and copy without the mouse", () => {
        named();
        key("compare-recording");
        expect(graph().status).toBe("Record your voice first");
        key("record-voice");
        expect(commands("record")).toHaveLength(1);
        receive({ type: "recording", state: "recording" });
        key("compare-recording"); // not now
        key("record-voice");
        expect(commands("record-stop")).toHaveLength(1);
        take({ filename: "take1.wav" });
        key("compare-recording");
        expect(graph().take).toMatchObject({ comparing: true });
        key("compare-recording");
        expect(graph().take).toMatchObject({ comparing: false });
        key("copy-recording");
        expect(root().querySelector(".sae-menu")!.textContent).toBe("Copy into:FrontBack");
      });

      it("Stop ends a recording too", () => {
        key("stop"); // nothing runs
        key("record-voice");
        receive({ type: "recording", state: "recording" });
        key("stop");
        expect(commands("record-stop")).toHaveLength(1);
        expect(commands("stop")).toEqual([]);
      });
    });

    it("Compare plays by itself after a recording when that is wanted (SPEC C34)", () => {
      const played = () => vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts.map((audio) => (audio as HTMLAudioElement).getAttribute("src"));
      again(1);
      expect(played()).toEqual([]);
      root().querySelector<HTMLButtonElement>('[data-sae-menu="record-voice"]')!.click();
      root().querySelector<HTMLInputElement>('[data-testid="sae-split-0-record-voice-compare"]')!.click();
      again(2);
      expect(graph().take).toMatchObject({ attempt: 2, comparing: true });
      expect(played()).toEqual(["a.wav"]);
      button("record-voice").click(); // at once again
      expect(graph().take).toMatchObject({ comparing: false, phase: "counting" });
    });

    describe("Compare (SPEC C26)", () => {
      const compare = () => root().querySelector<HTMLButtonElement>(".sae-compare")!;
      const clip = () => vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts.map((audio) => (audio as HTMLAudioElement).getAttribute("src"));
      // The clip's audio reaches its end; its element is the first one that played.
      const ended = () => (vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts[0] as HTMLAudioElement).dispatchEvent(new Event("ended"));

      it("plays the speaker once, whatever Repeat says, and then the chosen attempt", () => {
        again(1);
        again(2);
        attempt(1).click();
        compare().click();
        expect([compare().textContent, compare().title]).toEqual(["Stop", "Stop comparing"]);
        expect(clip()).toEqual(["a.wav"]);
        expect(graph().take).toMatchObject({ comparing: true, playback: "stopped" });
        ended();
        expect(clip()).toEqual(["a.wav", "take1.wav"]);
        expect(graph()).toMatchObject({ take: { comparing: true, playback: "playing" } });
        (vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts[1] as HTMLAudioElement).dispatchEvent(new Event("ended"));
        expect(graph().take).toMatchObject({ comparing: false, playback: "stopped" });
        expect(compare().textContent).toBe("Compare");
      });

      it("stops at once in either turn, and another number is meant from then on", () => {
        again(1);
        again(2);
        compare().click();
        attempt(1).click();
        expect(graph().take).toMatchObject({ attempt: 1, comparing: true });
        compare().click();
        expect(graph().take).toMatchObject({ comparing: false, playback: "stopped" });
        ended();
        expect(clip()).toEqual(["a.wav"]);
        compare().click();
        ended();
        expect(clip().slice(-1)).toEqual(["take1.wav"]);
        compare().click();
        expect(graph().take).toMatchObject({ comparing: false, playback: "stopped" });
      });

      it("the toolbar's Play takes over", () => {
        again(1);
        compare().click();
        button("play").click(); // it is Pause now
        expect(graph().take).toMatchObject({ comparing: false });
        button("play").click();
        ended();
        expect(clip()).not.toContain("take1.wav");
      });
    });

    it("the oldest goes when there are more than ten", () => {
      for (let number = 1; number <= 11; number++) again(number);
      expect(graph().take).toMatchObject({ attempt: 11, attempts: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11] });
      expect(commands("remove-take")).toEqual([]); // its file stays, as every recording's
    });
  });

  it("a take shorter than the rest of the clip leaves the timeline as it was", () => {
    page().setCursor(0, 100);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    take({ duration_ms: 500 });
    expect(graph()).toMatchObject({ durationMs: 1000, viewportEndMs: 1000, take: { startMs: 100, endMs: 600 } });
  });

  it("a recording that fails says why, unlocks and leaves the graph as it was", () => {
    page().setCursor(0, 900);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    pass(800);
    receive({ type: "status", kind: "error", text: "Unable to start audio input.", code: "AQE-RECORDING-001" });
    expect(graph()).toMatchObject({ status: "AQE-RECORDING-001: Unable to start audio input.", take: null, durationMs: 1000, viewportEndMs: 1000, cursorMs: 900 });
    expect(enabled()).toEqual(["record-voice"]);
    pass(100);
    expect(graph().cursorMs).toBe(900);
  });

  it("a new recording leaves the last one in sight; Redraw and an edit each take all away", () => {
    recorded();
    button("record-voice").click();
    expect(graph()).toMatchObject({ durationMs: 2500, take: { attempt: 2, attempts: [1] } });
    expect(graph().take?.phase).not.toBe("ready");
    receive({ type: "recording", state: "recording" });
    take();
    drawn();
    expect(graph()).toMatchObject({ take: null, durationMs: 1000 });
    expect(enabled()).toEqual(["record-voice"]);
    recorded();
    button("slower").click();
    receive({ type: "field", file: 0, filename: "a2.wav", html: "[sound:a2.wav]" });
    expect(enabled()).toEqual(["record-voice"]); // the new graph is still to come: a press would wait for it
    receive({ type: "graph", file: 0, filename: "a2.wav", duration_ms: 1500, pitch_min_hz: null, pitch_max_hz: null, times_ms: [0], pitch_hz: [null], intensity: [0], decoder: "praat" });
    expect(graph()).toMatchObject({ take: null, durationMs: 1500 });
    expect(enabled()).toEqual(["record-voice"]);
  });

  it("an edit that keeps the clip's length keeps the recording, another file of the field does not (F-GRA-02)", () => {
    recorded();
    button("slower").click();
    receive({ type: "field", file: 0, filename: "a2.wav", html: "[sound:a2.wav]" });
    const second = { type: "graph", file: 0, filename: "a2.wav", duration_ms: 1100, pitch_min_hz: null, pitch_max_hz: null, times_ms: [0], pitch_hz: [null], intensity: [0], decoder: "praat" };
    receive(second);
    expect(graph()).toMatchObject({ take: { phase: "ready" } });
    expect(enabled()).toContain("play-recording");
    receive({ type: "source", files: ["b.wav"] });
    receive({ ...second, filename: "b.wav" });
    expect(graph()).toMatchObject({ take: null });
  });

  it("an analysis asked for before Record that comes back during it does not end the recording", () => {
    page().setCursor(0, 500);
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    pass(800);
    receive({ type: "graph", file: 0, filename: "a.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300, times_ms: [0, 10], pitch_hz: [100, 300], intensity: [0, 1], decoder: "praat" });
    pass(100);
    expect(graph()).toMatchObject({ cursorMs: 1400, durationMs: 1400, take: { phase: "recording" } });
    button("record-voice").click();
    take();
    expect(graph()).toMatchObject({ durationMs: 2100, take: { phase: "ready" } });
  });

  it("the next note starts without a take, in a toolbar like a new one", () => {
    const panel = button("record-voice").closest(".sae-panel")!;
    button("record-voice").click();
    receive({ type: "recording", state: "recording" });
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["c.wav"] }], test: true });
    expect(button("record-voice").closest(".sae-panel")).toBe(panel);
    expect(button("record-voice").outerHTML).toBe(
      '<button type="button" class="sae-button" data-sae-command="record-voice" title="Record your voice for this graph">Record</button>',
    );
    pass(100);
    expect(graph().take).toBeNull();
  });
});

describe("New buttons on the graph, from Settings", () => {
  const settings = { markers: 250, quick: { ...DEFAULT_QUICK, voice_recording_countdown_seconds: 3 } };
  const adopt = () => (runtime as unknown as { adopt(data: unknown): void }).adopt(settings);
  const numbers = () => root().querySelectorAll("[data-sae-attempt]").length;

  it("leave the attempts on it", () => {
    drawn();
    recorded();
    adopt();
    expect([numbers(), graph().take!.phase]).toEqual([1, "ready"]);
  });

  it("disturb no recording that is counted down, and the attempts are back after it", () => {
    vi.useFakeTimers();
    drawn();
    recorded();
    adopt();
    button("record-voice").click(); // counts from 3
    (runtime as unknown as { adopt(data: unknown): void }).adopt({ ...settings, markers: 400 });
    vi.advanceTimersByTime(3000);
    expect(commands("record").length).toBe(2);
    receive({ type: "recording", state: "recording" });
    button("record-voice").click();
    take();
    expect([numbers(), graph().take!.phase]).toEqual([2, "ready"]);
  });
});

describe("A countdown that is called off (SPEC C44)", () => {
  const status = () => root().querySelector(".sae-status")!.textContent;
  beforeEach(() => {
    drawn();
    recorded();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    sent = [];
    runtime.receive({ type: "defaults", note: "n1", ord: 0, quick: { voice_recording_countdown_seconds: 3 }, play: { repeat: false, pause: 0 } });
    button("record-voice").click();
    vi.advanceTimersByTime(1000);
  });

  const calledOff = () => {
    vi.advanceTimersByTime(9000);
    expect([commands("record"), status(), button("slower").disabled]).toEqual([[], "Recording canceled.", false]);
    expect([button("record-voice").title, button("record-voice").disabled]).toEqual(["Record your voice for this graph", false]);
    expect(graph().take!.phase).toBe("ready"); // the attempt before it is there again
  };

  it("by a second press on Record", () => {
    expect([button("record-voice").title, button("record-voice").disabled]).toEqual(["Cancel the countdown", false]);
    button("record-voice").click();
    calledOff();
  });

  it("by Esc, which then does nothing else", () => {
    const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    document.body.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    calledOff();
  });

  it("but Esc is Anki's when nothing counts, and once Python records", () => {
    vi.advanceTimersByTime(2000);
    expect([commands("record").length, button("record-voice").disabled]).toEqual([1, true]);
    const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    document.body.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);
  });
});

describe("Redraw with attempts on the graph (SPEC C45)", () => {
  const status = () => root().querySelector(".sae-status")!;
  const choose = (name: string) => status().querySelector<HTMLButtonElement>(`[data-testid="sae-redraw-${name}-0"]`)!.click();
  beforeEach(() => {
    drawn();
    recorded();
    sent = [];
    button("graph").click();
  });

  it("asks first, and keeps them", () => {
    expect([commands("analyze"), graph().take!.phase]).toEqual([[], "ready"]);
    expect(status().textContent).toContain("Redraw removes your attempts from the graph (1).");
    choose("keep");
    expect([commands("analyze"), graph().take!.phase, status().textContent]).toEqual([[], "ready", ""]);
  });

  it("removes them when told so, and says nothing about a line that is gone", () => {
    choose("go");
    expect([commands("analyze").length, graph().take]).toEqual([1, null]);
    receive({
      type: "graph", file: 0, filename: "a.wav", duration_ms: 1000, pitch_min_hz: 100, pitch_max_hz: 300,
      times_ms: [0, 10], pitch_hz: [100, 150], intensity: [0, 0.5], decoder: "praat",
    });
    expect(status().textContent).toBe("");
    button("graph").click(); // no attempts any more: at once
    expect(commands("analyze").length).toBe(2);
  });
});

describe("The countdown before a recording (F-TB-21)", () => {
  it("counts down over the graph and in the status line, then records", () => {
    drawn();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    root().querySelector<HTMLButtonElement>('[data-sae-menu="record-voice"]')!.click();
    const menu = root().querySelector<HTMLElement>(".sae-popover")!;
    expect(menu.querySelector("strong")!.textContent).toBe("Voice recording countdown (s)");
    expect(menu.querySelector(".sae-pop-desc")!.textContent).toBe("Choose how many seconds to count down before recording starts. See video");
    expect(Array.from(menu.querySelectorAll("[data-sae-preset]"), (node) => node.textContent)).toEqual(["0s", "3s", "5s"]);
    expect(Array.from(menu.querySelectorAll(".sae-pop-range span"), (node) => node.textContent)).toEqual(["0s", "10s"]);
    expect(menu.querySelector(".sae-pop-run")).toBeNull();
    menu.querySelector<HTMLButtonElement>('[data-sae-preset="3"]')!.click();
    menu.querySelector<HTMLButtonElement>("[data-sae-save]")!.click();
    expect(commands("defaults")[0].values).toEqual({ voice_recording_countdown_seconds: 3, compare_after_recording: false });
    button("record-voice").click(); // closes the menu
    const number = () => root().querySelector<HTMLElement>(".sae-graph-countdown");
    for (const left of [3, 2, 1]) {
      expect([number()!.textContent, number()!.getAttribute("aria-label")]).toEqual([String(left), `Recording starts in ${left}s`]);
      expect(graph().status).toBe(`Recording starts in ${left}s`);
      expect(commands("record")).toEqual([]);
      expect([button("record-voice").title, button("play").disabled]).toEqual(["Cancel the countdown", true]);
      vi.advanceTimersByTime(1000);
    }
    expect(number()).toBeNull();
    expect(commands("record")).toHaveLength(1);
  });

  it("a new default shows at once in the open popover", () => {
    root().querySelector<HTMLButtonElement>('[data-sae-menu="record-voice"]')!.click();
    receive({ type: "defaults", ord: 1, quick: { voice_recording_countdown_seconds: 5 }, play: { repeat: false, pause: 0 } });
    const pressed = root().querySelectorAll('.sae-popover [data-sae-preset][aria-pressed="true"]');
    expect(Array.from(pressed, (node) => node.textContent)).toEqual(["5s"]);
  });

  it("another sound in the field ends it, and the toolbar works again", () => {
    drawn();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    runtime.receive({ type: "defaults", note: "n1", ord: 0, quick: { voice_recording_countdown_seconds: 2 }, play: { repeat: false, pause: 0 } });
    button("record-voice").click();
    expect(button("slower").disabled).toBe(true);
    receive({ type: "source", files: ["b.wav"] });
    expect([button("slower").disabled, graph().status]).toEqual([false, ""]);
    vi.advanceTimersByTime(5000);
    expect(commands("record")).toEqual([]);
  });

  it("another note ends it", () => {
    drawn();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    runtime.receive({ type: "defaults", note: "n1", ord: 0, quick: { voice_recording_countdown_seconds: 2 }, play: { repeat: false, pause: 0 } });
    button("record-voice").click();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["c.wav"] }], test: true });
    vi.advanceTimersByTime(5000);
    expect(commands("record")).toEqual([]);
  });
});

describe("Play yours, Share yours and Show yours (F-TB-22..24)", () => {
  const audio = () => vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts.slice(-1)[0] as HTMLAudioElement;
  beforeEach(() => {
    drawn();
    recorded();
  });

  it("plays and pauses the take, the line running from where it was recorded", () => {
    const { play, pause } = window.HTMLMediaElement.prototype;
    button("play-recording").click();
    expect(audio().getAttribute("src")).toBe("a__aqe_voice_1.wav");
    expect([button("play-recording").textContent, button("play-recording").title]).toEqual(["Pause yours", "Pause your recording"]);
    vi.spyOn(audio(), "currentTime", "get").mockReturnValue(0.4);
    vi.spyOn(audio(), "paused", "get").mockReturnValue(false);
    pass(16);
    expect(graph()).toMatchObject({ cursorMs: 1300, take: { playback: "playing" } });
    vi.mocked(pause).mockClear();
    button("play-recording").click();
    expect(pause).toHaveBeenCalledTimes(1);
    expect(graph()).toMatchObject({ cursorMs: 1300, take: { playback: "paused" } });
    expect(button("play-recording").textContent).toBe("Play yours");
    button("play-recording").click();
    expect(play).toHaveBeenCalledTimes(2);
    audio().dispatchEvent(new Event("ended"));
    expect(graph()).toMatchObject({ cursorMs: 900, take: { playback: "stopped" } });
    expect(button("play-recording").textContent).toBe("Play yours");
  });

  it("only one of the two voices plays at a time", () => {
    button("play-recording").click();
    const mine = audio();
    button("play").click();
    expect(audio()).not.toBe(mine);
    expect(graph().take?.playback).toBe("stopped");
    button("play-recording").click();
    expect(button("play").textContent).toBe("Play");
    expect(graph().take?.playback).toBe("playing");
    button("slower").click();
    expect(graph().take?.playback).toBe("stopped");
  });

  it("shares and shows the take, with the field's own share target", () => {
    button("show-recording-file").click();
    expect(commands("reveal")).toEqual([{ cmd: "reveal", note: "n1", ord: 0, file: 0, take: "a__aqe_voice_1.wav" }]);
    button("share-recording").click();
    expect(commands("share")).toEqual([{ cmd: "share", note: "n1", ord: 0, file: 0, target: "litterbox", take: "a__aqe_voice_1.wav" }]);
    expect(graph().status).toBe("Sharing to Litterbox...");
    expect(button("slower").disabled).toBe(true);
    receive({ type: "status", kind: "info", text: "Copied Litterbox link for a__aqe_voice_1.wav: x" });
    expect(enabled()).toEqual(RECORDING); // the take is still there
  });
});

describe("a pause that nobody asked for", () => {
  const audios: HTMLAudioElement[] = [];
  const pausedByTheBrowser = () => audios[audios.length - 1].dispatchEvent(new Event("pause")); // jsdom's are always paused

  beforeEach(() => {
    audios.length = 0;
    const Real = window.Audio;
    vi.stubGlobal("Audio", function (...args: []) {
      const made = new Real(...args);
      audios.push(made);
      return made;
    });
    drawn();
    recorded();
    button("play-recording").click();
  });

  afterEach(() => void vi.unstubAllGlobals());

  it("just after our start is played over once", () => {
    const starts = vi.mocked(window.HTMLMediaElement.prototype.play).mock.calls.length;
    pass(40);
    pausedByTheBrowser();
    expect(vi.mocked(window.HTMLMediaElement.prototype.play).mock.calls.length).toBe(starts + 1);
    expect(graph().take?.playback).toBe("playing");
    pausedByTheBrowser();
    expect(graph().take?.playback).toBe("paused");
  });

  it("later, as by a media key, shows in the button, which plays on", () => {
    pass(1000);
    pausedByTheBrowser();
    expect([graph().take?.playback, button("play-recording").textContent]).toEqual(["paused", "Play yours"]);
    button("play-recording").click();
    expect(graph().take?.playback).toBe("playing");
  });
});
