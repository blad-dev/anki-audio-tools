// The Batch dialog's page: what it offers, what it sends, and a run's progress and end (F-BAT-01..03, F-BAT-06).
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import type { BatchView, DialogEvent, DialogView, QuickSettings } from "../src/shared/contracts";

const QUICK = {
  speed_step: 1.5,
  volume_step_db: 15,
  output_format: "source",
  size_reduction_mode: "normal",
  size_reduction_bitrate_kbps: 50,
  size_reduction_sample_rate_hz: 32000,
  size_reduction_channels: 1,
  denoise_algorithm: "standard",
  dpdfnet_attn_limit_db: 12,
  pause_aggressiveness: "normal",
  pause_detection_algorithm: "silencedetect",
  pause_silencedetect_threshold_db: -40,
  pause_silencedetect_min_silence_seconds: 0.3,
  pause_silencedetect_min_speech_seconds: 0.1,
  pause_silencedetect_preprocess_denoise: true,
  pause_silero_threshold: 0.5,
  pause_silero_min_silence_seconds: 0.45,
  pause_silero_min_speech_seconds: 0.1,
  pause_silero_preprocess_denoise: false,
} as QuickSettings;
const PRESETS = [
  { id: "clean", name: "Clean", transforms: true, graph: false },
  { id: "look", name: "Look", transforms: false, graph: true },
];
const VIEW: BatchView = {
  view: "batch",
  notes: 3,
  groups: [
    { name: "Basic", fields: ["Front", "Back"] },
    { name: "Cloze", fields: ["Text"] },
  ],
  presets: PRESETS,
  quick: QUICK,
};
let sent: Array<Record<string, unknown>>;
let show: (message: DialogView | DialogEvent) => void;

const find = <T extends HTMLElement>(id: string) => document.querySelector<T>(`[data-testid="${id}"]`)!;
const status = () => find("run-status").textContent;
const names = () => [...document.querySelectorAll(".sae-grid label>span:first-child,.sae-grid .sae-field>span:first-child")].map((node) => node.textContent);
const last = () => sent[sent.length - 1];

function choose(id: string, value: string): void {
  const node = find<HTMLSelectElement>(id);
  node.value = value;
  expect(node.value).toBe(value);
  node.dispatchEvent(new Event("change", { bubbles: true }));
}

function type(id: string, value: string): void {
  const node = find<HTMLInputElement>(id);
  node.value = value;
  node.dispatchEvent(new Event("input", { bubbles: true }));
}

function start(operation?: string): Record<string, unknown> {
  show(VIEW);
  if (operation) choose("batch-operation", operation);
  find("batch-start").click();
  return last();
}

// Once: the page stays for the session, and each test shows its own view.
beforeAll(async () => {
  document.body.innerHTML = '<main id="sae-dialog"></main>';
  Object.assign(window, { pycmd: (message: string) => sent.push(JSON.parse(message)) });
  await import("../src/dialogs/host");
  show = (window as unknown as { __snappyDialog: typeof show }).__snappyDialog;
});

beforeEach(() => {
  sent = [];
});

describe("The Batch form", () => {
  it("offers the original's operations, Preset only when there is one, and every field of every note type", () => {
    show(VIEW);
    const texts = (id: string) => [...find<HTMLSelectElement>(id).options].map((option) => option.text);
    expect(texts("batch-operation")).toEqual(["Graph", "Convert", "Compress Audio", "Denoise", "Shorten Pauses", "Slower", "Faster", "Volume -", "Volume +", "Same Loudness", "Preset"]);
    expect(texts("batch-source-field")).toEqual(["Basic / Front", "Basic / Back", "Cloze / Text"]);
    expect(names()).toEqual(["Operation", "Source field", "Target field"]);
    show({ ...VIEW, presets: [] });
    expect(texts("batch-operation")).not.toContain("Preset");
  });

  it("asks for a graph target field only for the graph", () => {
    expect(start()).toEqual({ cmd: "batch-start", operation: "graph", source_field: "Front", target_field: "Front", parameters: {} });
    expect(start("faster")).toEqual({ cmd: "batch-start", operation: "faster", source_field: "Front", parameters: { speed_step: 1.5 } });
  });

  it("asks for a preset's own target fields", () => {
    show(VIEW);
    choose("batch-operation", "preset");
    expect(names()).toEqual(["Operation", "Preset", "Source field", "Audio target field"]);
    choose("batch-preset", "look");
    expect(names()).toEqual(["Operation", "Preset", "Source field", "Graph target field"]);
    choose("batch-graph-target-field", "Back");
    find("batch-start").click();
    expect(last()).toEqual({ cmd: "batch-start", operation: "preset", source_field: "Front", preset_id: "look", graph_target_field: "Back", parameters: {} });
  });

  it("keeps the chosen fields and settings when the operation changes", () => {
    show(VIEW);
    choose("batch-source-field", "Text");
    choose("batch-operation", "volume_up");
    type("batch-volume-step-db", "99"); // over its range
    choose("batch-operation", "volume_down");
    find("batch-start").click();
    expect(last()).toMatchObject({ source_field: "Text", parameters: { volume_step_db: 40 } });
  });

  it("sends the numbers of the chosen pause level and detector, by a preset step's names", () => {
    show(VIEW);
    choose("batch-operation", "remove_pauses");
    find("batch-pause-detection-algorithm-silero_vad").click();
    find("batch-pause-aggressiveness-aggressive").click();
    const threshold = find<HTMLInputElement>("batch-pause-threshold");
    expect(threshold.max).toBe("1");
    type("batch-pause-min-speech-seconds", "0.25");
    find("batch-start").click();
    expect(last().parameters).toEqual({
      pause_aggressiveness: "aggressive",
      pause_detection_algorithm: "silero_vad",
      pause_threshold: Number(threshold.value),
      pause_min_silence_seconds: Number(find<HTMLInputElement>("batch-pause-min-silence-seconds").value),
      pause_min_speech_seconds: 0.25,
      pause_preprocess_denoise: false,
    });
    expect(threshold.value).not.toBe("0.5");
  });

  it("sends a compression level's caps, or the ones typed", () => {
    show(VIEW);
    choose("batch-operation", "reduce_size");
    expect(find<HTMLInputElement>("batch-size-reduction-bitrate-kbps").value).toBe("50"); // the saved one
    find("batch-size-reduction-mode-gentle").click();
    choose("batch-size-reduction-channels", "1");
    find("batch-start").click();
    expect(last().parameters).toEqual({
      size_reduction_mode: "gentle",
      size_reduction_bitrate_kbps: Number(find<HTMLInputElement>("batch-size-reduction-bitrate-kbps").value),
      size_reduction_sample_rate_hz: Number(find<HTMLSelectElement>("batch-size-reduction-sample-rate-hz").value),
      size_reduction_channels: 1,
    });
  });

  it("shows and sends DPDFNet's aggressiveness only for DPDFNet", () => {
    expect(start("denoise").parameters).toEqual({ denoise_algorithm: "standard" });
    show(VIEW);
    choose("batch-operation", "denoise");
    const limit = find("batch-dpdfnet-attn-limit-db").parentElement!;
    expect(limit.hidden).toBe(true);
    find("batch-denoise-algorithm-dpdfnet").click();
    expect(limit.hidden).toBe(false);
    find("batch-dpdfnet-attn-limit-db-18").click();
    find("batch-start").click();
    expect(last().parameters).toEqual({ denoise_algorithm: "dpdfnet", dpdfnet_attn_limit_db: 18 });
    expect(start("convert").parameters).toEqual({ target_format: "source" });
  });
});

describe("A run", () => {
  const progress = (processed: number, ...lines: string[]): DialogEvent => ({ type: "progress", processed, total: 3, failures: 1, text: `at ${processed}`, lines });
  const log = () => document.querySelector("pre")!.textContent;

  it("locks the form, says how far it is, and ends for good", () => {
    start("faster");
    expect(status()).toBe("Starting Faster batch...");
    expect(document.querySelectorAll(".sae-grid :is(select,input,button):not(:disabled)")).toHaveLength(0);
    expect([find<HTMLButtonElement>("batch-start").disabled, find("batch-cancel").hidden]).toEqual([true, false]);
    show(progress(1, "a", "b"));
    show(progress(2, "<b>c</b>"));
    expect(log()).toBe("a\nb\n<b>c</b>");
    expect(status()).toBe("at 2");
    expect(find("batch-progress-status").dataset.failures).toBe("1");
    expect(document.querySelector("progress")!.value).toBe(2);
    show({ type: "end", text: "Completed: all.", again: false });
    expect([status(), log()!.endsWith("\nCompleted: all.")]).toEqual(["Completed: all.", true]);
    expect([find<HTMLButtonElement>("batch-start").disabled, find("batch-cancel").hidden]).toEqual([true, true]);
    const close = [...document.querySelectorAll<HTMLButtonElement>("footer button")].find((node) => node.textContent === "Close")!;
    close.click();
    expect(last()).toEqual({ cmd: "close" });
  });

  it("cancels once, and says so until the run has stopped", () => {
    start("faster");
    find("batch-cancel").click();
    find("batch-cancel").click();
    expect(sent.filter((command) => command.cmd === "cancel")).toHaveLength(1);
    expect(log()).toBe("Cancel requested; stopping after the current note.");
  });

  it("can be started again when something was still to choose, and links the error's help", () => {
    start("faster");
    show({ type: "end", text: "Choose a source field before starting.", code: "AQE-BATCH-001", again: true });
    expect(status()).toBe("AQE-BATCH-001: Choose a source field before starting. Help");
    expect(find("run-status").querySelector("a")!.href).toBe("https://ganqqwerty.github.io/anki-audio-tools/errors/AQE-BATCH-001/");
    expect(find<HTMLButtonElement>("batch-start").disabled).toBe(false);
    find("batch-start").click();
    expect(log()).toBe("");
  });

  it("a control's tooltip says why it is disabled", () => {
    const tip = (node: HTMLElement): string | null => {
      node.dispatchEvent(new Event("pointerover", { bubbles: true }));
      return document.querySelector(".sae-tooltip")!.textContent;
    };
    start("remove_pauses");
    expect(tip(find("batch-pause-aggressiveness-aggressive"))).toMatch(/^Aggressive\nCuts shorter.*\n\nDisabled while the batch is running\.$/);
    expect(tip(find("batch-operation"))).toBe("What do you want to do to the audio?\n\nDisabled while the batch is running.");
    show({ type: "end", text: "Done.", again: false });
    expect(tip(find("batch-start"))).toBe("Start\n\nThis batch is already finished.");
  });

  it("writes a preset's audio back to the source field until another target is chosen", () => {
    show(VIEW);
    choose("batch-operation", "preset");
    choose("batch-source-field", "Back");
    const target = () => find<HTMLSelectElement>("batch-audio-target-field").value;
    expect(target()).toBe("Back");
    find("batch-start").click();
    expect(last()).toMatchObject({ source_field: "Back", audio_target_field: "Back" });

    show(VIEW);
    choose("batch-operation", "preset");
    choose("batch-audio-target-field", "Text");
    choose("batch-source-field", "Back");
    expect(target()).toBe("Text");
    choose("batch-operation", "faster");
    choose("batch-operation", "preset");
    expect(target()).toBe("Text");
  });
});

describe("The warning before a field's content is replaced (SPEC C53)", () => {
  const WARNING: DialogEvent = { type: "batch-warning", field: "Back", notes: 312, total: 500, example: "der <b>Vertrag</b>", on: true };
  const warned = (event: Partial<typeof WARNING> = {}): HTMLElement => {
    start();
    show({ ...WARNING, ...event } as DialogEvent);
    sent = [];
    return find("batch-warning");
  };

  it("says which field, how many notes and an example, and the run waits", () => {
    const text = warned().textContent;
    for (const part of ["“Back”", "312", "500", "der <b>Vertrag</b>"]) expect(text).toContain(part);
    expect(find("batch-warning").getAttribute("role")).toBe("alert");
    expect(document.activeElement).toBe(find("batch-warning-cancel")); // Enter does no harm
    expect(find<HTMLButtonElement>("batch-start").disabled).toBe(true); // one question, one place to answer it
    expect(find<HTMLSelectElement>("batch-operation").disabled).toBe(false);
    expect(status()).not.toContain("Starting");
  });

  it("Replace and Start sends the same request, with the user's yes", () => {
    const first = start();
    expect(first).not.toHaveProperty("replace");
    show(WARNING);
    find("batch-warning-replace").click();
    expect(last()).toEqual({ ...first, replace: true });
    expect(find("batch-warning")).toBeNull();
    expect(find<HTMLSelectElement>("batch-operation").disabled).toBe(true);
  });

  it("Cancel leaves the form as it was", () => {
    warned();
    find("batch-warning-cancel").click();
    expect(find("batch-warning")).toBeNull();
    expect(sent).toEqual([]);
    expect(find<HTMLButtonElement>("batch-start").disabled).toBe(false);
    expect(document.activeElement).toBe(find("batch-start"));
  });

  it("goes when another choice makes it untrue", () => {
    warned();
    choose("batch-operation", "slower");
    expect(find("batch-warning")).toBeNull();
    expect(find<HTMLButtonElement>("batch-start").disabled).toBe(false);
  });

  it("can be turned off, and then still waits for an answer", () => {
    warned();
    find("batch-warning-off").click();
    expect(sent).toEqual([{ cmd: "batch-warning-off" }]);
    show({ ...WARNING, on: false } as DialogEvent);
    expect(document.querySelectorAll('[data-testid="batch-warning"]')).toHaveLength(1);
    expect(find("batch-warning-off")).toBeNull();
    find("batch-warning-replace").click();
    expect(last()).toHaveProperty("replace", true);
  });
});
