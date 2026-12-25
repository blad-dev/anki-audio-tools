// The Presets and Triggers tabs: what each control writes, what is shown as wrong, and what Save sends (F-SET-03, F-SET-04).
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import DEFAULTS from "../../addon/snappy_audio_editor/config.json";
import type { DialogEvent, DialogView, NoteTypesEvent, PresetConfig, SettingsConfig, SettingsView, TriggerConfig } from "../src/shared/contracts";

const { _config_version, ...CONFIG } = DEFAULTS as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars
const ABOUT = { version: "2.0.0", addon_id: "snappy", collection: true, folder: "/a", log_file: "/a/log", commit: "", commit_message: "", platform: "linux", engine_folder: "/a/bin" };
const GRAPH = { graph_voice_range: "general", graph_recording_condition: "auto", graph_smoothness: "very_smooth", graph_connect_short_dropouts_ms: 240, graph_voice_lock: "balanced" };
const NOTE_TYPES: NoteTypesEvent["note_types"] = [
  { id: 11, name: "Basic", fields: ["Front", "Back"] },
  { id: 22, name: "Vocabulary", fields: ["Word", "Audio", "Front"] },
];
const FASTER: PresetConfig = { id: "p1", name: "Faster", steps: [{ id: "s1", operation: "faster", parameters: { speed_step: 1.25 } }], graph: { enabled: false, parameters: GRAPH } };
const DRAWN: PresetConfig = { id: "p2", name: "Drawn", steps: [], graph: { enabled: true, parameters: GRAPH } };
const RULE: TriggerConfig = { id: "t1", name: "Convert", enabled: true, event: "edit", note_type: { id: 22, name: "Vocabulary" }, source_field: "Audio", action_type: "operation", operation: "convert", preset_id: null, target_field: null, parameters: { target_format: "flac" } };
const KEYS = { play: "Ctrl+Shift+Space", graph: "Ctrl+Shift+G", undo: "Ctrl+Shift+Z", redo: "Ctrl+Shift+Y" };
let sent: Array<Record<string, unknown>>;
let receive: (message: DialogView | DialogEvent) => void;

const find = <T extends HTMLElement>(id: string) => document.querySelector<T>(`[data-testid="${id}"]`)!;
const click = (id: string) => find(id).click();
const texts = (selector: string) => [...document.querySelectorAll(selector)].map((node) => node.textContent);
const names = (kind: string) => texts(`[data-testid^="${kind}-list-"] > span`);
const options = (id: string) => [...find<HTMLSelectElement>(id).options].map((option) => option.text);

function show(tab: string, config: Partial<SettingsConfig> = {}, noteTypes = true): void {
  receive({ view: "settings", config: { ...JSON.parse(JSON.stringify(CONFIG)), ...JSON.parse(JSON.stringify(config)) }, about: ABOUT, shortcuts: KEYS } as unknown as SettingsView);
  if (noteTypes) receive({ type: "note-types", note_types: NOTE_TYPES });
  click(`settings-tab-${tab}`);
}

function type(id: string, value: string): void {
  find<HTMLInputElement>(id).value = value;
  find(id).dispatchEvent(new Event("input", { bubbles: true }));
}

function pick(id: string, value: string): void {
  find<HTMLSelectElement>(id).value = value;
  find(id).dispatchEvent(new Event("change", { bubbles: true }));
}

function saved(): SettingsConfig {
  click("settings-save");
  return (sent[sent.length - 1] as { config: SettingsConfig }).config;
}
const presets = () => saved().audio_processing_presets;
const rules = () => saved().audio_trigger_rules;

beforeAll(async () => {
  document.body.innerHTML = '<main id="sae-dialog"></main>';
  Object.assign(window, { pycmd: (message: string) => sent.push(JSON.parse(message)) });
  await import("../src/dialogs/host");
  receive = (window as unknown as { __snappyDialog: typeof receive }).__snappyDialog;
});

beforeEach(() => {
  document.getElementById("sae-dialog")!.replaceChildren(); // every window has a page of its own
  sent = [];
});

describe("The Presets tab (F-SET-03)", () => {
  it("says so when there is none", () => {
    show("presets", { audio_processing_presets: [] });
    expect(texts(".sae-preset-editor")).toEqual(["No presets yet."]);
  });

  it("adds a preset that denoises as the settings say, and saves it", () => {
    show("presets", { audio_processing_presets: [], denoise_algorithm: "dpdfnet", dpdfnet_attn_limit_db: 6 });
    click("preset-add");
    type("preset-name", "Clean graph");
    click("preset-graph-enabled");
    const [preset] = presets();
    expect(preset).toEqual({
      id: expect.stringMatching(/^preset_[a-z0-9]+_[a-z0-9]+$/),
      name: "Clean graph",
      steps: [{ id: expect.stringMatching(/^step_/), operation: "denoise", parameters: { denoise_algorithm: "dpdfnet", dpdfnet_attn_limit_db: 6 } }],
      graph: { enabled: true, parameters: GRAPH },
    });
    expect(texts('[data-testid^="preset-list-"]')).toEqual(["Clean graph1 / Graph"]);
  });

  it("gives every new one a name of its own", () => {
    show("presets", { audio_processing_presets: [] });
    click("preset-add");
    click("preset-add");
    expect(names("preset")).toEqual(["New preset", "New preset 2"]);
    expect(find("preset-validation")).toBeNull();
  });

  it("shows the preset that is clicked, and keeps the others as they are", () => {
    show("presets", { audio_processing_presets: [FASTER, DRAWN] });
    expect(find<HTMLInputElement>("preset-name").value).toBe("Faster");
    click("preset-list-p2");
    expect(find<HTMLInputElement>("preset-name").value).toBe("Drawn");
    expect(presets()).toEqual([FASTER, DRAWN]);
  });

  it("copies and deletes the shown one", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    click("preset-duplicate");
    expect(names("preset")).toEqual(["Faster", "Faster Copy"]);
    type("preset-step-0-speed-step", "2");
    const [first, copy] = presets();
    expect(first).toEqual(FASTER);
    expect(copy!.id).not.toBe("p1");
    expect(copy!.steps[0]!.id).not.toBe("s1");
    expect(copy!.steps[0]!.parameters).toEqual({ speed_step: 2 });
    click("preset-delete");
    expect(presets()).toEqual([FASTER]);
    expect(find<HTMLInputElement>("preset-name").value).toBe("Faster");
  });

  it("says when something is unsaved, and when it is as before again (SPEC C25)", () => {
    const told = () => sent.filter(({ cmd }) => cmd === "settings-changed").map(({ unsaved }) => unsaved);
    show("presets", { audio_processing_presets: [FASTER] });
    for (const tab of ["triggers", "shortcuts", "diagnostics", "general", "presets"]) click(`settings-tab-${tab}`);
    expect(told()).toEqual([]); // looking changes nothing
    type("preset-name", "Fast");
    type("preset-name", "Faster!");
    expect(told()).toEqual([true]);
    type("preset-name", "Faster");
    expect(told()).toEqual([true, false]);
    click("preset-add-step");
    expect(told()).toEqual([true, false, true]);
  });

  it("a step without settings of its own shows none", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    pick("preset-add-step-operation", "loudness");
    click("preset-add-step");
    expect(document.querySelector('[data-testid="preset-step-0-speed-step"]')).not.toBeNull();
    expect(document.querySelector('[data-testid="preset-step-1-volume-step-db"]')).toBeNull();
  });

  it("adds, moves and removes steps", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    expect(options("preset-add-step-operation")).toEqual(["Denoise", "Shorten Pauses", "Convert", "Slower", "Faster", "Volume -", "Volume +", "Same Loudness"]);
    pick("preset-add-step-operation", "volume_up");
    click("preset-add-step");
    click("preset-add-step");
    expect(texts(".sae-preset-step strong")).toEqual(["1. Faster", "2. Volume +", "3. Volume +"]);
    const press = (id: string, key: string) => {
      find(id).focus();
      find(id).dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
    };
    press("preset-step-0-move", "ArrowUp"); // it is the first
    press("preset-step-2-move", "ArrowDown");
    expect(texts(".sae-preset-step strong")).toEqual(["1. Faster", "2. Volume +", "3. Volume +"]);
    press("preset-step-1-move", "ArrowUp");
    expect(texts(".sae-preset-step strong")).toEqual(["1. Volume +", "2. Faster", "3. Volume +"]);
    expect(document.activeElement).toBe(find("preset-step-0-move"));
    click("preset-step-2-remove");
    expect(presets()[0]!.steps.map((step) => [step.operation, step.parameters])).toEqual([["volume_up", { volume_step_db: CONFIG.volume_step_db }], ["faster", { speed_step: 1.25 }]]);
  });

  it.each([
    ["convert", { target_format: CONFIG.output_format }],
    ["slower", { speed_step: CONFIG.speed_step }],
    ["volume_down", { volume_step_db: CONFIG.volume_step_db }],
  ])("a step set to %s starts from the settings", (operation, parameters) => {
    show("presets", { audio_processing_presets: [FASTER] });
    pick("preset-step-0-operation", operation);
    expect(presets()[0]!.steps[0]).toEqual({ id: "s1", operation, parameters });
  });

  it("offers DPDFNet's level only for DPDFNet", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    pick("preset-step-0-operation", "denoise");
    expect(find("preset-step-0-dpdfnet")).toBeNull();
    click("preset-step-0-denoise-dpdfnet");
    click("preset-step-0-dpdfnet-18");
    expect(presets()[0]!.steps[0]!.parameters).toMatchObject({ denoise_algorithm: "dpdfnet", dpdfnet_attn_limit_db: 18 });
  });

  it("a pause level and a detector bring their numbers", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    pick("preset-step-0-operation", "remove_pauses");
    pick("preset-step-0-pause-detector", "silencedetect");
    click("preset-step-0-pause-aggressiveness-aggressive");
    const loud = presets()[0]!.steps[0]!.parameters;
    expect(loud).toMatchObject({ pause_aggressiveness: "aggressive", pause_detection_algorithm: "silencedetect" });
    expect(loud.pause_threshold).toBeLessThan(0);
    pick("preset-step-0-pause-detector", "silero_vad");
    const { pause_threshold } = presets()[0]!.steps[0]!.parameters as { pause_threshold: number };
    expect(pause_threshold).toBeGreaterThan(0); // a probability, not decibels
    expect(pause_threshold).toBeLessThanOrEqual(1);
    type("preset-step-0-pause-min-silence-seconds", "0.7");
    click("preset-step-0-pause-preprocess");
    expect(presets()[0]!.steps[0]!.parameters).toMatchObject({ pause_min_silence_seconds: 0.7 });
  });

  it("shows how the graph is drawn once one is wanted", () => {
    show("presets", { audio_processing_presets: [FASTER] });
    expect(find("preset-graph-voice-range")).toBeNull();
    click("preset-graph-enabled");
    pick("preset-graph-voice-range", "high");
    type("preset-graph-connect-short-dropouts-ms", "90");
    expect(presets()[0]!.graph).toEqual({ enabled: true, parameters: { ...GRAPH, graph_voice_range: "high", graph_connect_short_dropouts_ms: 90 } });
  });

  it("says what is wrong, and lets Save try all the same", () => {
    show("presets", { audio_processing_presets: [FASTER, { ...DRAWN, name: "faster" }] });
    expect(texts('[data-testid="preset-validation"] p')).toEqual(["Preset name is duplicated: faster."]);
    expect(find("preset-validation").getAttribute("role")).toBe("alert"); // read aloud
    type("preset-name", " ");
    click("preset-step-0-remove");
    expect(texts('[data-testid="preset-validation"] p')).toEqual(["Preset names cannot be empty.", "? needs at least one step or graph output."]);
    expect(find<HTMLButtonElement>("settings-save").disabled).toBe(false);
  });

  it("only looking changes nothing", () => {
    const bare = { ...FASTER, steps: [{ id: "s1", operation: "remove_pauses", parameters: {} }] } as PresetConfig;
    show("presets", { audio_processing_presets: [bare] });
    expect(presets()).toEqual([bare]);
  });
});

describe("The Triggers tab (F-SET-04)", () => {
  it("adds a rule for the first note type and saves it", () => {
    show("triggers", { audio_trigger_rules: [] });
    expect(texts(".sae-preset-editor")).toEqual(["No trigger rules yet."]);
    click("trigger-add");
    type("trigger-name", "On add");
    expect(find("trigger-validation")).toBeNull();
    expect(rules()).toEqual([
      { id: expect.stringMatching(/^trigger_/), name: "On add", enabled: true, event: "add", note_type: { id: 11, name: "Basic" }, source_field: "Front", action_type: "operation", operation: "convert", preset_id: null, target_field: null, parameters: { target_format: CONFIG.output_format } },
    ]);
    expect(texts('[data-testid^="trigger-list-"]')).toEqual(["On addadd / convert"]);
  });

  it("a new note type keeps the field only if it has it", () => {
    show("triggers", { audio_trigger_rules: [RULE] });
    expect(options("trigger-source-field")).toEqual(["Word", "Audio", "Front"]);
    pick("trigger-note-type", "11");
    expect(rules()[0]).toMatchObject({ note_type: { id: 11, name: "Basic" }, source_field: "Front", parameters: { target_format: "flac" } });
  });

  it("a graph needs a target field", () => {
    show("triggers", { audio_trigger_rules: [RULE] });
    expect(find("trigger-target-field")).toBeNull();
    pick("trigger-operation", "graph");
    expect(texts('[data-testid="trigger-validation"] p')).toEqual(["Convert needs a graph target field."]);
    expect(options("trigger-target-field")).toEqual(["Choose field", "Word", "Front"]); // not the sound's own
    expect(find("trigger-target-field").closest("label")!.textContent).toContain("The graph replaces everything in this field.");
    pick("trigger-target-field", "Front");
    expect(find("trigger-validation")).toBeNull();
    expect(rules()[0]).toMatchObject({ operation: "graph", target_field: "Front", parameters: GRAPH });
    pick("trigger-operation", "slower");
    expect(rules()[0]).toMatchObject({ target_field: null, parameters: { speed_step: CONFIG.speed_step } });
  });

  it("a graph never takes the place of its sound", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, operation: "graph", target_field: "Audio", parameters: GRAPH }] }); // as the original allowed
    expect(texts('[data-testid="trigger-validation"] p')).toEqual(["Convert needs a graph target field."]);
    expect((find("trigger-target-field") as HTMLSelectElement).value).toBe("");
    pick("trigger-target-field", "Word");
    expect(find("trigger-validation")).toBeNull();
    pick("trigger-source-field", "Word");
    expect(rules()[0]).toMatchObject({ source_field: "Word", target_field: null });
    expect(options("trigger-target-field")).toEqual(["Choose field", "Audio", "Front"]);
  });

  it("says which format the toolbar writes then", () => {
    const converting: PresetConfig = { ...FASTER, id: "p3", steps: [{ id: "s1", operation: "convert", parameters: { target_format: "wav" } }, ...FASTER.steps] };
    show("triggers", { audio_trigger_rules: [RULE], audio_processing_presets: [FASTER, converting] });
    expect(find("trigger-format-note").textContent).toBe("Toolbar edits of this sound are saved as FLAC, too. A format you choose with Convert stays.");
    pick("trigger-operation", "slower");
    expect(find("trigger-format-note")).toBeNull();
    pick("trigger-action-type", "preset");
    expect(find("trigger-format-note")).toBeNull();
    pick("trigger-preset", "p3");
    expect(find("trigger-format-note").textContent).toContain("WAV");
  });

  it.each([
    ["the last step that makes a format", [["convert", { target_format: "flac" }], ["reduce_size", {}]], "MP3"],
    ["the default format, not given", [["convert", {}], ["faster", {}]], "WAV"],
    ["no step to convert", [["faster", {}], ["reduce_size", {}]], null],
    ["a step that keeps the format", [["convert", { target_format: "source" }]], null],
    ["a preset that is gone", null, null],
  ] as const)("names the format of a preset: %s", (_what, steps, format) => {
    const own = (steps ?? []).map(([operation, parameters], i) => ({ id: `s${i}`, operation, parameters }));
    const presets = steps ? [{ ...FASTER, id: "own", steps: own as PresetConfig["steps"] }] : [];
    show("triggers", { output_format: "wav", audio_trigger_rules: [{ ...RULE, action_type: "preset", operation: null, preset_id: "own", parameters: {} }], audio_processing_presets: presets });
    expect(find("trigger-action-type")).not.toBeNull();
    const note = find("trigger-format-note");
    if (format) expect(note.textContent).toContain(` ${format},`);
    else expect(note).toBeNull();
  });

  it("runs a preset instead", () => {
    show("triggers", { audio_trigger_rules: [RULE], audio_processing_presets: [FASTER, DRAWN] });
    pick("trigger-action-type", "preset");
    expect(rules()[0]).toMatchObject({ action_type: "preset", operation: null, preset_id: "p1", target_field: null, parameters: {} });
    pick("trigger-preset", "p2");
    pick("trigger-target-field", "Word");
    expect(texts('[data-testid^="trigger-list-"] small')).toEqual(["edit / Drawn"]);
    expect(rules()[0]).toMatchObject({ preset_id: "p2", target_field: "Word" });
    pick("trigger-action-type", "operation");
    expect(rules()[0]).toMatchObject({ operation: "convert", preset_id: null, target_field: null, parameters: { target_format: CONFIG.output_format } });
  });

  it("a preset that lost its graph takes its rules' target field with it", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, action_type: "preset", operation: null, preset_id: "p2", target_field: "Word", parameters: {} }], audio_processing_presets: [DRAWN] });
    click("settings-tab-presets");
    click("preset-add-step");
    click("preset-graph-enabled");
    expect(rules()[0]!.target_field).toBeNull();
  });

  it("says which of a rule's parts are gone, and shows none in their place", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, note_type: { id: 33, name: "Gone" } }, { ...RULE, id: "t2", name: "Second", source_field: "Old" }] });
    expect(texts('[data-testid="trigger-validation"] p')).toEqual(["Convert has an unavailable note type.", "Second source field is unavailable."]);
    expect(find<HTMLSelectElement>("trigger-note-type").selectedIndex).toBe(-1);
  });

  it("knows a note type by its name where the rule has no id for it", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, note_type: { id: null, name: "Vocabulary" } }] });
    expect(find("trigger-validation")).toBeNull();
    expect(find<HTMLSelectElement>("trigger-note-type").selectedOptions[0]!.text).toBe("Vocabulary");
    show("triggers", { audio_trigger_rules: [{ ...RULE, note_type: { id: null, name: "Gone" } }] });
    expect(texts('[data-testid="trigger-validation"] p')).toEqual(["Convert has an unavailable note type."]);
  });

  it("knows a note type by its id where both have one, also once it was renamed", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, note_type: { id: 22, name: "Basic" } }] });
    expect(find("trigger-validation")).toBeNull();
    expect(find<HTMLSelectElement>("trigger-note-type").selectedOptions[0]!.text).toBe("Vocabulary");
  });

  it("loses the target field with the preset that drew into it", () => {
    show("triggers", { audio_trigger_rules: [{ ...RULE, action_type: "preset", operation: null, preset_id: "p2", target_field: "Word", parameters: {} }], audio_processing_presets: [DRAWN] });
    click("settings-tab-presets");
    click("preset-delete");
    expect(rules()[0]).toMatchObject({ preset_id: "p2", target_field: null });
  });

  it("switches, copies and deletes a rule", () => {
    show("triggers", { audio_trigger_rules: [RULE] });
    click("trigger-duplicate");
    expect(names("trigger")).toEqual(["Convert", "Convert Copy"]);
    click("trigger-enabled");
    pick("trigger-event", "add");
    const [first, copy] = rules();
    expect(first).toEqual(RULE);
    expect(copy).toMatchObject({ enabled: false, event: "add" });
    click("trigger-delete");
    expect(rules()).toEqual([RULE]);
  });

  it("waits for the note types, which are asked for however fast the tab is opened", async () => {
    show("triggers", { audio_trigger_rules: [RULE] }, false);
    expect(sent).toEqual([{ cmd: "note-types" }]);
    expect(find<HTMLButtonElement>("trigger-add").disabled).toBe(true);
    expect(find("trigger-validation")).toBeNull(); // nothing is known to be gone yet
    receive({ type: "note-types", note_types: NOTE_TYPES });
    expect(find<HTMLButtonElement>("trigger-add").disabled).toBe(false);
    expect(find<HTMLSelectElement>("trigger-source-field").value).toBe("Audio");
    await vi.waitFor(() => expect(sent).toHaveLength(1));
  });
});
