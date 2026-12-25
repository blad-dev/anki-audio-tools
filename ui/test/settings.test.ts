// The Settings window's page: its tabs, what each control writes and what Save sends (F-SET).
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import DEFAULTS from "../../addon/snappy_audio_editor/config.json";
import type { DialogEvent, DialogView, SettingsConfig, SettingsView } from "../src/shared/contracts";

const { _config_version, ...CONFIG } = DEFAULTS as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars
const ABOUT = { version: "2.0.0", addon_id: "snappy", collection: true, folder: "/a", log_file: "/a/log", commit: "", commit_message: "", engine_status: "Starting", platform: "linux", engine_folder: "/a/bin" };
const KEYS = { play: "Ctrl+Shift+Space", graph: "Ctrl+Shift+G", undo: "Ctrl+Shift+Z", redo: "Ctrl+Shift+Y" };
let sent: Array<Record<string, unknown>>;
let receive: (message: DialogView | DialogEvent) => void;

const find = <T extends HTMLElement>(id: string) => document.querySelector<T>(`[data-testid="${id}"]`)!;
const box = (id: string) => find<HTMLInputElement>(id);
const card = (slug: string) => find(`button-settings-${slug}`);

async function show(config: Partial<SettingsConfig> = {}): Promise<void> {
  receive({ view: "settings", config: { ...structuredClone(CONFIG), ...config }, about: ABOUT, shortcuts: KEYS } as unknown as SettingsView);
  await allCards();
  expect(sent).toEqual([{ cmd: "note-types" }]); // once everything shows
  sent = [];
}

const allCards = () => vi.waitFor(() => expect(card("settings")).not.toBeNull());

function type(node: HTMLInputElement, value: string): void {
  node.value = value;
  node.dispatchEvent(new Event("input", { bubbles: true }));
}

/** What Save sends that differs from what the window opened with. */
function saved(): Record<string, unknown> {
  find("settings-save").click();
  const { cmd, config } = sent[sent.length - 1] as { cmd: string; config: Record<string, unknown> };
  expect(cmd).toBe("settings-save");
  expect(Object.keys(config).sort()).toEqual(Object.keys(CONFIG).sort());
  return Object.fromEntries(Object.entries(config).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(CONFIG[key])));
}

beforeAll(async () => {
  document.body.innerHTML = '<main id="sae-dialog"></main>';
  Object.assign(window, { pycmd: (message: string) => sent.push(JSON.parse(message)) });
  await import("../src/dialogs/host");
  receive = (window as unknown as { __snappyDialog: typeof receive }).__snappyDialog;
});

beforeEach(() => {
  sent = [];
  document.getElementById("sae-dialog")!.replaceChildren(); // every window has a page of its own
});

describe("The Settings window (F-SET-01)", () => {
  it("names itself and its version, and opens on General", async () => {
    await show();
    expect(document.querySelector("h1")!.textContent).toBe("Snappy Audio Editor Settings");
    expect(document.querySelector(".sae-version")!.textContent).toBe("v2.0.0");
    expect(document.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe("General");
  });

  it("stays on its tab when it is sent new values", async () => {
    await show();
    find("settings-tab-shortcuts").click();
    receive({ view: "settings", config: { ...CONFIG, speed_step: 1.3 }, about: ABOUT, shortcuts: {} } as never);
    expect(document.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe("Shortcuts");
  });

  it("keeps a change of the user's when it is sent new values just then", async () => {
    await show();
    type(box("volume-step-db"), "7");
    receive({ view: "settings", config: { ...CONFIG, speed_step: 1.3 }, about: ABOUT, shortcuts: {} } as never);
    await allCards();
    expect(box("volume-step-db").value).toBe("7");
    expect((find("settings-apply") as HTMLButtonElement).disabled).toBe(false);
    expect(sent).toContainEqual({ cmd: "settings-changed", unsaved: true });
    expect(saved()).toEqual({ volume_step_db: 7, speed_step: 1.3 });
  });

  it("Apply saves and stays open, and only works when something changed", async () => {
    await show();
    const apply = find("settings-apply") as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    const field = box("volume-step-db");
    field.value = "7";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    expect(apply.disabled).toBe(false);
    apply.click();
    const { config, ...rest } = sent[sent.length - 1] as { config: SettingsConfig };
    expect(rest).toEqual({ cmd: "settings-save", apply: true });
    expect(config.volume_step_db).toBe(7);
    receive({ type: "settings-applied" });
    expect(apply.disabled).toBe(true);
    expect(sent[sent.length - 1]).toEqual({ cmd: "settings-changed", unsaved: false });
  });

  it("the text size is a slider and a number, and the preview shows it", async () => {
    await show();
    const [number, slider] = [box("size"), box("size-slider")];
    for (const control of [number, slider]) expect(control.getAttribute("aria-label")).toBe("Text size");
    const size = () => find("toolbar-preview").style.getPropertyValue("--sae-size");
    slider.value = "135";
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    expect(number.value).toBe("135");
    expect(size()).toBe("1.35");
    number.value = "110";
    number.dispatchEvent(new Event("input", { bubbles: true }));
    expect(slider.value).toBe("110");
    number.value = "83.6";
    number.dispatchEvent(new Event("input", { bubbles: true }));
    number.dispatchEvent(new Event("change", { bubbles: true }));
    expect(number.value).toBe("84");
    find("settings-apply").click();
    receive({ type: "settings-applied" }); // the window itself has that size now
    expect(size()).toBe("1");
    expect(saved()).toEqual({ interface_size_percent: 84 });
  });

  it("a size chosen while Apply still saves is shown against the one that was applied", async () => {
    await show();
    const slider = box("size-slider");
    const drag = (percent: string) => {
      slider.value = percent;
      slider.dispatchEvent(new Event("input", { bubbles: true }));
    };
    drag("150");
    find("settings-apply").click();
    drag("180");
    receive({ type: "settings-applied" }); // the window has 150 now
    expect(find("toolbar-preview").style.getPropertyValue("--sae-size")).toBe("1.2");
    expect((find("settings-apply") as HTMLButtonElement).disabled).toBe(false);
  });

  it("a number field shows what it saves", async () => {
    await show();
    const field = box("volume-step-db");
    const before = field.value;
    type(field, "3");
    type(field, ""); // cleared: as it was
    field.dispatchEvent(new Event("change", { bubbles: true }));
    expect(field.value).toBe(before);
    const limit = box("max-speed");
    type(limit, "900");
    limit.dispatchEvent(new Event("change", { bubbles: true }));
    expect(limit.value).toBe(limit.max);
    expect(saved()).toEqual({}); // both are what they were
  });

  it("saves nothing new when nothing was changed", async () => {
    await show();
    expect(saved()).toEqual({});
  });

  it("cancels and asks Python for the defaults", async () => {
    await show();
    find("settings-cancel").click();
    find("settings-reset-defaults").click();
    expect(sent).toEqual([{ cmd: "close" }, { cmd: "settings-reset" }]);
  });

  it("offers the original's settings only when it is installed, and not over unsaved changes", async () => {
    await show();
    const offer = () => find<HTMLButtonElement>("settings-import");
    expect(offer().hidden).toBe(true);
    receive({ type: "original-found" });
    expect(offer().hidden).toBe(false);
    offer().click();
    expect(sent).toEqual([{ cmd: "settings-import" }]);
    find("settings-tab-diagnostics").click();
    box("debug-logging").click();
    expect(offer().disabled).toBe(true);
    box("debug-logging").click();
    expect(offer().disabled).toBe(false);
  });

  it("says why the settings were not saved, until the next try", async () => {
    await show();
    receive({ type: "settings-error", text: "Preset name must not be empty", code: "AQE-SETTINGS-001" });
    expect(find("save-error").textContent).toBe("AQE-SETTINGS-001: Preset name must not be empty Help");
    find("settings-save").click();
    expect(find("save-error")).toBeNull();
  });

  it("keeps what was changed when another tab is opened and closed", async () => {
    await show();
    box("enable-reviewer-editor").click();
    const [general, ...others] = document.querySelectorAll<HTMLElement>('[role="tab"]');
    others[0]?.click();
    general.click();
    expect(box("enable-reviewer-editor").checked).toBe(true);
    expect(saved()).toEqual({ enable_reviewer_editor: true });
  });
});

describe("General: which buttons the toolbar shows (F-SET-02)", () => {
  it("tells a screen reader which button each switch and each drawing means", async () => {
    await show();
    const names = Array.from(document.querySelectorAll<HTMLInputElement>('.sae-card input[data-testid*="-visibility-show"],.sae-card input[data-testid$="-mode-icon"]'), (node) => node.getAttribute("aria-label"));
    expect(names).toContain("Convert: Show");
    expect(names).toContain("Convert: Icon");
    expect(names.every(Boolean)).toBe(true);
    expect(new Set(names).size).toBe(names.length);
    const unnamed = Array.from(document.querySelectorAll(".sae-preview-bar button")).filter((node) => !node.textContent!.trim() && !node.getAttribute("aria-label"));
    expect(unnamed).toEqual([]);
  });

  it("has a card for every button, the grouped ones in one", async () => {
    await show();
    const cards = [...find("toolbar-visibility-buttons").children];
    expect(cards.map((node) => node.querySelector("h4")!.textContent)).toEqual([
      "Play", "Graph", "Folder", "Share", "Copy to field", "Preset", "Denoise", "Shorten Pauses", "Slower", "Faster", "Volume -", "Volume +", "Same Loudness", "Markers", "Record / Play yours",
      "Pitch Hum", "Convert", "Compress Audio", "Copy Region", "Delete Region", "Delete the rest", "Undo", "Redo", "Settings",
    ]);
    expect(find("button-settings-denoise-standard-description").textContent).toBe("Removes noise and sometimes background music.");
    // A button with nothing more to set has one line, and still its two switches.
    expect(card("show-file").classList.contains("sae-bare")).toBe(true);
    expect(card("show-file").querySelectorAll("input").length).toBe(2);
    expect(card("settings").classList.contains("sae-bare")).toBe(true);
    expect(card("play").classList.contains("sae-bare")).toBe(false);
    expect(document.body.textContent).not.toContain("No extra settings");
  });

  it("shows the toolbar as it will be", async () => {
    await show({ visible_editor_buttons: ["aqe:play", "aqe:faster"], audio_processing_presets: [] });
    const buttons = () => [...find("toolbar-preview").querySelectorAll<HTMLElement>("button:not(.sae-split-toggle)")].map((node) => node.textContent || `(${node.getAttribute("aria-label")})`);
    const modes = structuredClone(CONFIG.editor_button_modes) as Record<string, string>;
    const drawn = (command: string, label: string) => (modes[command] === "icon" ? `(${label})` : label);
    expect(buttons()).toEqual([drawn("aqe:play", "Play"), drawn("aqe:faster", "Faster")]);
    expect(find("toolbar-preview").hasAttribute("inert")).toBe(true);
    box("button-settings-faster-visibility-show").click();
    if (modes["aqe:play"] === "icon") box("button-settings-play-mode-icon").click();
    expect(buttons()).toEqual(["Play"]);
    box("button-settings-preset-visibility-show").click(); // there is no preset
    expect(buttons()).toEqual(["Play"]);
    box("button-settings-play-visibility-show").click();
    expect(find("toolbar-preview").textContent).toBe("No buttons");
    box("button-settings-delete-rest-visibility-show").click();
    expect(find("toolbar-preview").textContent).toContain("Selected region");
  });

  it("shows and hides a button, and draws it as an icon or as text", async () => {
    await show();
    expect([box("button-settings-convert-visibility-show").checked, box("button-settings-convert-mode-icon").checked]).toEqual([false, false]);
    box("button-settings-convert-visibility-show").click();
    box("button-settings-play-visibility-show").click();
    box("button-settings-convert-mode-icon").click();
    const { visible_editor_buttons: visible, editor_button_modes: modes, ...rest } = saved() as { visible_editor_buttons: string[]; editor_button_modes: object };
    expect(rest).toEqual({});
    expect(visible).toContain("aqe:convert");
    expect(visible).not.toContain("aqe:play");
    expect(visible).toHaveLength(CONFIG.visible_editor_buttons.length);
    expect(modes).toEqual({ ...CONFIG.editor_button_modes, "aqe:convert": "icon" });
  });

  it("shows the recording buttons together, each as an icon or as text", async () => {
    await show();
    expect(box("button-settings-record-voice-visibility-show")).toBeNull();
    const shown = () => (saved() as { visible_editor_buttons: string[] }).visible_editor_buttons.filter((id) => id.includes("record"));
    box("button-settings-record-play-yours-visibility-show").click();
    expect(shown()).toEqual([]);
    box("button-settings-record-play-yours-visibility-show").click();
    box("button-settings-play-recording-mode-icon").click();
    const now = saved() as { visible_editor_buttons: string[]; editor_button_modes: Record<string, string> };
    expect(now.visible_editor_buttons.filter((id) => id.includes("record"))).toEqual(["aqe:record-voice", "aqe:play-recording", "aqe:share-recording", "aqe:show-recording-file"]);
    expect(now.editor_button_modes["aqe:play-recording"]).toBe("text");
  });

  it("shows the markers' buttons one by one, or both with their panel", async () => {
    await show();
    box("button-settings-chorusing-next-visibility-show").click();
    expect(box("button-settings-chorusing-visibility-show").checked).toBe(true);
    box("button-settings-chorusing-previous-visibility-show").click();
    expect(box("button-settings-chorusing-visibility-show").checked).toBe(false);
    box("button-settings-chorusing-visibility-show").click();
    expect(box("button-settings-chorusing-next-visibility-show").checked).toBe(true);
    expect((saved().visible_editor_buttons as string[]).filter((id) => id.includes("chorusing"))).toHaveLength(2);
  });

  it("tells where Settings are once their button is hidden, with a picture that grows", async () => {
    await show();
    expect(find("settings-hidden-warning")).toBeNull();
    box("button-settings-settings-visibility-show").click();
    expect(find("settings-hidden-warning").textContent).toContain("Settings remain available from Tools -> Snappy Audio Editor -> Settings.");
    const thumbnail = find("settings-hidden-warning-thumbnail");
    thumbnail.click();
    expect([thumbnail.getAttribute("aria-expanded"), find("settings-hidden-warning-expanded-image") !== null]).toEqual(["true", true]);
    thumbnail.click();
    expect(find("settings-hidden-warning-expanded-image")).toBeNull();
    box("button-settings-settings-visibility-show").click();
    expect(find("settings-hidden-warning")).toBeNull();
  });
});

describe("General: each button's own settings (F-SET-02)", () => {
  it.each([
    ["repeat-playback-by-default", { repeat_playback_by_default: true }],
    ["chorusing-auto-advance-by-default", { chorusing_auto_advance_by_default: true }],
    ["play-on-open", { play_on_open: false }],
    ["show-graph-by-default", { show_graph_by_default: false }],
    ["selection-marker-shift-buttons-enabled", { selection_marker_shift_buttons_enabled: true }],
    ["deep-filter-post-filter", { deep_filter_post_filter: false }],
    ["share-target-catbox", { share_target: "catbox" }],
    ["graph-voice-range-high", { graph_voice_range: "high" }],
    ["graph-recording-condition-noisy", { graph_recording_condition: "noisy" }],
    ["graph-smoothness-raw", { graph_smoothness: "raw" }],
    ["graph-voice-lock-stable", { graph_voice_lock: "stable" }],
    ["output-format-mp3", { output_format: "mp3" }],
    ["denoise-algorithm-voice_only", { denoise_algorithm: "voice_only" }],
    ["dpdfnet-attn-limit-db-18", { dpdfnet_attn_limit_db: 18 }],
    ["pitch-hum-mode-pitch_tier", { pitch_hum_mode: "pitch_tier" }],
    ["pause-detection-algorithm-silero_vad", { pause_detection_algorithm: "silero_vad" }],
  ])("a click on %s", async (id, change) => {
    await show();
    find(id).click();
    expect(saved()).toEqual(change);
  });

  it.each([
    ["repeat-pause-seconds", "1.5", { repeat_pause_seconds: 1.5 }],
    ["chorusing-auto-advance-repeats", "99", { chorusing_auto_advance_repeats: 20 }],
    ["voice-recording-countdown-seconds", "4", { voice_recording_countdown_seconds: 4 }],
    ["recording-reminder-minutes", "3", { recording_reminder_minutes: 3 }],
    ["recording-stop-minutes", "200", { recording_stop_minutes: 120 }],
    ["recording-reminder-again-minutes", "0", { recording_reminder_again_minutes: 1 }],
    ["graph-connect-short-dropouts-ms", "90", { graph_connect_short_dropouts_ms: 90 }],
    ["min-speed", "0.5", { min_speed: 0.5 }],
    ["max-speed", "3", { max_speed: 3 }],
    ["volume-step-db", "6", { volume_step_db: 6 }],
    ["min-volume-db", "-20", { min_volume_db: -20 }],
    ["max-volume-db", "20", { max_volume_db: 20 }],
    ["settings-pause-threshold", "-35", { pause_silencedetect_threshold_db: -35 }],
    ["settings-size-reduction-bitrate-kbps", "96", { size_reduction_bitrate_kbps: 96 }],
  ])("%s set to %s", async (id, value, change) => {
    await show();
    type(box(id), value);
    expect(saved()).toEqual(change);
  });

  it("shows one setting on two cards with the same value", async () => {
    await show();
    for (const [first, second, key] of [["slower", "faster", "speed_step"], ["undo", "redo", "editor_history_size"]] as const) {
      const [one, other] = [first, second].map((slug) => card(slug).querySelector<HTMLInputElement>('input[type="number"]')!);
      type(one, "3");
      expect(other.value).toBe("3");
      expect(saved()[key]).toBe(3);
    }
  });

  it("begins with the language: Anki's, or one of ours by its own name", async () => {
    await show();
    const language = find("language") as unknown as HTMLSelectElement;
    expect(document.querySelector(".sae-tab-panel select")).toBe(language);
    expect([...language.options].map(({ value, text }) => [value, text])).toEqual([
      ["", "Like Anki"], ["en", "English"], ["de", "Deutsch"], ["ja", "日本語"], ["ru", "Русский"], ["vi", "Tiếng Việt"], ["zh_CN", "简体中文"], ["zh_TW", "繁體中文"],
    ]);
    expect(language.value).toBe("");
    language.value = "ru";
    language.dispatchEvent(new Event("change", { bubbles: true }));
    expect(saved()).toEqual({ language: "ru" });
  });

  it("sets how many files Batch and Export work on at once", async () => {
    await show();
    expect(find("batch-files-at-once-0").ariaChecked).toBe("true");
    find("batch-files-at-once-8").click();
    expect(find("batch-files-at-once-0").ariaChecked).toBe("false");
    expect(saved()).toEqual({ batch_files_at_once: 8 });
  });

  it("Batch's warning can be turned off", async () => {
    await show();
    expect(box("batch-warn-before-replacing").checked).toBe(true);
    box("batch-warn-before-replacing").click();
    expect(saved()).toEqual({ batch_warn_before_replacing: false });
  });

  describe("points at a setting that was changed elsewhere (SPEC C53)", () => {
    const POINT: DialogEvent = { type: "show-setting", setting: "batch_warn_before_replacing", value: false };
    const line = () => box("batch-warn-before-replacing").closest("label")!;

    it("from any tab, also before its cards are there, and stops after some seconds", async () => {
      await show();
      find("settings-tab-shortcuts").click();
      receive(POINT);
      await vi.waitFor(() => expect(line().classList).toContain("sae-pointed"));
      expect(document.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe("General");
      expect(box("batch-warn-before-replacing").checked).toBe(false);
      expect(document.activeElement).toBe(box("batch-warn-before-replacing"));
      await vi.waitFor(() => expect(line().classList).not.toContain("sae-pointed"), { timeout: 5000 });
    });

    it("when the window has only just opened", async () => {
      receive({ view: "settings", config: structuredClone(CONFIG), about: ABOUT, shortcuts: KEYS } as unknown as SettingsView);
      receive(POINT);
      await vi.waitFor(() => expect(line().classList).toContain("sae-pointed"));
    });

    it("and keeps what the user has changed and not saved", async () => {
      await show();
      type(box("volume-step-db"), "7");
      receive(POINT);
      await vi.waitFor(() => expect(line().classList).toContain("sae-pointed"));
      expect(box("volume-step-db").value).toBe("7");
      expect((find("settings-apply") as HTMLButtonElement).disabled).toBe(false);
      expect(saved()).toEqual({ volume_step_db: 7, batch_warn_before_replacing: false });
    });

    it("which is no change to save", async () => {
      await show();
      receive(POINT);
      await vi.waitFor(() => expect(line().classList).toContain("sae-pointed"));
      expect((find("settings-apply") as HTMLButtonElement).disabled).toBe(true);
      expect(sent.filter(({ cmd }) => cmd === "settings-changed")).toEqual([]);
    });
  });

  it("takes a level's own numbers, for the detector in use", async () => {
    await show();
    find("size-reduction-mode-aggressive").click();
    find("pause-detection-algorithm-silero_vad").click();
    find("pause-aggressiveness-gentle").click();
    const now = saved();
    expect(now).toMatchObject({ size_reduction_mode: "aggressive", pause_aggressiveness: "gentle", pause_detection_algorithm: "silero_vad" });
    expect(now.pause_silero_min_silence_seconds).not.toBe(CONFIG.pause_silero_min_silence_seconds);
    expect(now.pause_silencedetect_threshold_db).toBeUndefined();
    expect(box("settings-size-reduction-bitrate-kbps").value).toBe(String(now.size_reduction_bitrate_kbps));
  });

  it("shows the moving pictures in the tooltips of three controls", async () => {
    await show();
    const demos = [...document.querySelectorAll<HTMLElement>("[data-sae-demo]")].map((node) => node.dataset.saeDemo);
    expect(demos).toEqual(["demo-marker-shift.webm", "demo-shorten-pauses.webm", "demo-chorusing.webm"]);
    const title = card("chorusing").querySelector("[data-sae-demo]")!;
    title.dispatchEvent(new Event("pointerover", { bubbles: true }));
    const bubble = document.querySelector(".sae-tooltip")!;
    expect(bubble.textContent).toBe("Move the selected region between practice markers.");
    expect(bubble.querySelector("video")!.getAttribute("src")).toMatch(/demo-chorusing\.webm$/);
    box("enable-reviewer-editor").dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect((bubble as HTMLElement).hidden).toBe(true);
  });
});

describe("Diagnostics & About", () => {
  const tell = (event: Record<string, unknown>) => receive({ type: "diagnostics", ...event } as DialogEvent);
  const text = (id: string) => find(id)?.textContent;

  beforeEach(async () => {
    await show();
    find("settings-tab-diagnostics").click();
  });

  it("tells what is installed and follows the engine", () => {
    const facts = Object.fromEntries([...document.querySelectorAll(".sae-facts>div")].map((row) => [row.children[0]!.textContent, row.children[1]!.textContent]));
    expect(facts).toEqual({
      "Add-on ID": "snappy",
      "Collection available": "Yes",
      "Add-on folder": "/a",
      "Log file": "/a/log",
      "Release commit": "n/a",
      "Release message": "n/a",
      "Runtime status": "Starting",
      "Runtime platform": "linux",
      "Runtime folder": "/a/bin",
    });
    receive({ type: "engine-status", text: "Ready" });
    expect(text("runtime-status")).toBe("Ready");
  });

  it("saves the two switches", () => {
    const { debug_logging: debug, show_ffmpeg_commands: commands } = CONFIG as Record<string, boolean>;
    find("debug-logging").click();
    find("show-ffmpeg-commands").click();
    expect(saved()).toEqual({ debug_logging: !debug, show_ffmpeg_commands: !commands });
  });

  it("shows the links and who made it only on this tab", () => {
    const links = [...document.querySelectorAll<HTMLAnchorElement>(".sae-resources a")].map((node) => node.textContent);
    expect(links).toEqual(["Website", "Report a bug", "Request an idea"]);
    expect(document.querySelector(".sae-resources")!.textContent).toContain("Includes code from Anki Audio Quick Editor by Iurii Katkov.");
    find("settings-tab-presets").click();
    expect(document.querySelector(".sae-resources")).toBeNull();
  });

  it("checks the health and shows the report, also after a look at another tab", () => {
    expect(text("health-message")).toBe("Not run yet");
    find("run-health-check").click();
    expect(sent).toEqual([{ cmd: "health-check" }]);
    expect(text("health-message")).toBe("Running health check...");
    tell({ job: "health-check", text: "Checking MP3", percent: 5 });
    expect(find("health-progress").hidden).toBe(false);
    expect(text("health-progress")).toBe("5% - Checking MP3");
    find("settings-tab-presets").click();
    tell({ job: "health-check", text: "Health check completed", report: { engine: 1 } });
    find("settings-tab-diagnostics").click();
    expect(find("health-progress").hidden).toBe(true);
    expect(text("health-message")).toBe("Health check completed");
    expect(JSON.parse(text("health-report")!)).toEqual({ engine: 1 });
  });

  it("says how the other buttons did", () => {
    find("reveal-support-report").click();
    expect(text("diagnostics-message")).toBe("Preparing support report...");
    tell({ job: "support-report", text: "Support report revealed: /a/r.txt" });
    expect(text("diagnostics-message")).toBe("Support report revealed: /a/r.txt");
    find("show-log-file").click();
    tell({ job: "show-log", text: "No such file.", code: "AQE-FILE-001" });
    expect(text("diagnostics-message")).toBe("AQE-FILE-001: No such file.");
    find("check-media").click();
    expect(sent).toEqual([{ cmd: "support-report" }, { cmd: "show-log" }, { cmd: "check-media" }]);
  });

  it("shows once that something went wrong and logs every time what it was", () => {
    const error = new Error("boom");
    window.dispatchEvent(new ErrorEvent("error", { error, message: "Uncaught Error: boom" }));
    window.dispatchEvent(new ErrorEvent("error", { message: "Script error." }));
    expect(document.querySelectorAll('[data-testid="frontend-runtime-error"]').length).toBe(1);
    expect(text("frontend-runtime-error")).toBe("AQE-FRONTEND-999: The interface hit an unexpected error.");
    expect(sent).toEqual([
      { cmd: "page-error", text: "Uncaught Error: boom", stack: error.stack },
      { cmd: "page-error", text: "Script error.", stack: "" },
    ]);
  });
});
