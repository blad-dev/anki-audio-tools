// editor-lazy.js: the split buttons' menus and popovers, the tooltips and the Help panel (SPEC §5.3, P12).
// editor-core.js fetches this file when the pointer or focus first reaches a toolbar and keeps it for every later note.
// It registers a factory; the runtime hands it a MenuHost, and everything else stays in the runtime.
import type {
  BridgeCommand,
  ConvertFormat,
  DenoiseAlgorithm,
  EditOp,
  NeuralModel,
  PauseAggressiveness,
  PauseDetector,
  QuickKey,
  QuickSettings,
  RecordingEvent,
  SizeReductionMode,
  SourceInfoEvent,
  TakeEvent,
} from "../shared/contracts";
import {
  PAUSE_AGGRESSIVENESS_LEVELS,
  PAUSE_SECONDS_RANGE,
  PAUSE_THRESHOLD_DB_RANGE,
  PAUSE_THRESHOLD_RANGE,
  SIZE_REDUCTION_BITRATE_KBPS_RANGE,
  SIZE_REDUCTION_CHANNELS_RANGE,
  SIZE_REDUCTION_LEVELS,
  SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES,
} from "../shared/contracts";
import { seekableCopy } from "./seekable";
import { DROPOUTS, FieldGraph, GRAPH_CHOICES, GRAPH_STYLE, GRAPH_TEXT, clampDropouts } from "./graph";
import { HELP_STYLE, helpBody } from "./help";
import { icon } from "./icons";
import { VIDEOS } from "./links";
import { POPOVER_STYLE, button, h, link, placePopover, slider, syncPin } from "./popover";
import { MARKERS_STYLE } from "./markers";
import { RECORDING_STYLE, Voices } from "./recording";
import { SELECTION_TOOLBAR_STYLE } from "./selection-toolbar";
import { TOOLTIP_STYLE, Tooltips } from "./tooltip";
import {
  DENOISE_NAMES,
  type ChoiceKind,
  type FieldControls,
  type GraphState,
  type MenuHost,
  type MenuKind,
  type Menus,
  type MenusFactory,
  type QuickKind,
  type TakeCommand,
  HUM_TITLE,
  PAUSES_TITLE,
  PAUSE_KEYS,
  QUICK_KEY,
  SHARE_TITLE,
  TITLES,
  compressTitle,
  convertTitle,
  denoiseTitle,
  formatLabel,
  isChoice,
  isEdit,
  levelLabel,
} from "./shared";

const TEXT = {
  bitrateHelp: "Sets the MP3 bitrate cap passed as -b:a. The renderer still avoids increasing known source bitrate.",
  sampleRateHelp: "Sets the sample-rate cap passed as -ar. The renderer omits upsampling when the source is already lower.",
  channelsHelp: "Sets the channel cap passed as -ac. Mono saves the most space; stereo preserves left/right separation.",
  sourceInfoLoading: "Loading source info...",
  playDescription: "Playback and repeat options for this field.",
  playAudio: "Play audio",
  playTitle: "Play or pause the current audio",
  playSelection: "Play or pause the selected audio fragment",
  playPart: "Play selection",
  pausePart: "Pause selection",
  busy: "Wait for the current audio operation to finish.",
  repeat: "Repeat",
  repeatTitle: "Repeat selected region, or the whole graph when no region is selected.",
  repeatPause: "Pause between repeats",
  autoAdvance: "Auto-advance",
  advanceAfter: "Advance after",
  noBack: "Draw the graph before moving between markers.",
  noForward: "Choose a longer selected region before moving forward.",
  saveDefaults: "Promote these settings to default",
  files: "Audio files in this field",
};
const SAVED_MS = 1400; // how long the save button shows that Python saved the defaults

// The Convert popover's formats (F-TB-11): the original's labels and descriptions; "source" is the Settings-only
// "Same as source", which converts nothing.
const FORMATS: ReadonlyArray<readonly [ConvertFormat, string]> = [
  ["mp3", "Most portable. Guaranteed to work in AnkiMobile and broadly supported everywhere."],
  ["m4a", "Small modern file with good quality, especially on Apple devices."],
  ["wav", "Uncompressed and large. Best for temporary editing, not daily review media."],
  ["flac", "Lossless and smaller than WAV. Good for archiving, but less portable than MP3."],
];

// Compress Audio (F-TB-12, F-OPS-18): the levels with the original's tooltips, and each level's own caps.
const LEVELS: ReadonlyArray<readonly [SizeReductionMode, string]> = [
  ["gentle", "Keeps stereo and normal sample rates when possible.\nBest when you only need modest savings."],
  ["normal", "Good default for phone review clips.\nUses lower bitrate and mono when safe."],
  ["aggressive", "Smallest files with more audible quality loss.\nUseful for throwaway or very space-constrained decks."],
];
const CAPS = ["size_reduction_bitrate_kbps", "size_reduction_sample_rate_hz", "size_reduction_channels"] as const;
type CapKey = (typeof CAPS)[number];
const COMPRESS_KEYS = ["size_reduction_mode", ...CAPS] as const;

// Shorten Pauses (F-TB-13, F-OPS-10): the levels with the original's descriptions, and the numbers each one starts from.
const PAUSE_LEVELS: ReadonlyArray<readonly [PauseAggressiveness, string]> = [
  ["gentle", "Removes only longer silences, usually above about 700 ms. Lowest risk of clipping natural rhythm."],
  ["normal", "Shortens common sentence gaps, usually above about 450 ms. Good default for review clips."],
  ["aggressive", "Cuts shorter pauses too, often above about 150 ms. Can make speech feel rushed."],
];
const DETECTORS: ReadonlyArray<readonly [PauseDetector, string, string]> = [
  ["silencedetect", "Silencedetect", "Uses ffmpeg silence detection with optional denoise preprocessing.\nGood default for noisy cards."],
  ["silero_vad", "Silero VAD", "Uses a speech detector trained to separate voice from silence.\nOften faster and better for normal speech clips."],
];
type PauseNumberKey = (typeof PAUSE_KEYS)[PauseDetector][0 | 1 | 2];
type PreprocessKey = (typeof PAUSE_KEYS)[PauseDetector][3];
interface PauseNumber {
  slug: string;
  label: string;
  help: string;
  range: readonly [number, number];
  step: number;
  unit: string;
}
const THRESHOLDS: Readonly<Record<PauseDetector, PauseNumber>> = {
  silencedetect: {
    slug: "threshold",
    label: "Threshold (dB)",
    help: "How quiet audio must be before ffmpeg treats it as silence. Use a less negative value, for example -35 dB, when background music or room noise should not be cut as a pause.",
    range: PAUSE_THRESHOLD_DB_RANGE,
    step: 0.5,
    unit: "dB",
  },
  silero_vad: {
    slug: "threshold",
    label: "Threshold (probability)",
    help: "How confident Silero must be that a frame is speech. Raise it, for example from 0.50 to 0.80, when background music or noise is being mistaken for speech.",
    range: PAUSE_THRESHOLD_RANGE,
    step: 0.01,
    unit: "",
  },
};
const PAUSE_LENGTHS: readonly PauseNumber[] = [
  {
    slug: "min-silence-seconds",
    label: "Min silence (s)",
    help: "The shortest detected pause that can be removed. Increase it to keep small natural gaps; decrease it to cut quick hesitations.",
    range: PAUSE_SECONDS_RANGE,
    step: 0.01,
    unit: "s",
  },
  {
    slug: "min-speech-seconds",
    label: "Min speech (s)",
    help: "The shortest speech or sound island that protects a gap from being merged into one pause. Increase it to preserve short words or breaths between pauses.",
    range: PAUSE_SECONDS_RANGE,
    step: 0.01,
    unit: "s",
  },
];
const pauseNumbersOf = (detector: PauseDetector): readonly PauseNumber[] => [THRESHOLDS[detector], ...PAUSE_LENGTHS];
const ALL_PAUSE_KEYS = ["pause_aggressiveness", "pause_detection_algorithm", ...PAUSE_KEYS.silencedetect, ...PAUSE_KEYS.silero_vad] as const;

// What a level sets for a detector: its numbers, and silencedetect hears a cleaned clip.
function pausePreset(detector: PauseDetector, choice: PauseAggressiveness): readonly [number, number, number, boolean] {
  const level = PAUSE_AGGRESSIVENESS_LEVELS[choice];
  return detector === "silero_vad"
    ? [level.silero_threshold, level.silero_min_silence_seconds, level.silero_min_speech_seconds, false]
    : [level.silencedetect_threshold_db, level.silencedetect_min_silence_seconds, level.silencedetect_min_speech_seconds, true];
}

function pauseNumber({ range, unit }: PauseNumber, raw: number): number {
  const value = Math.min(range[1], Math.max(range[0], raw));
  return unit === "s" ? Number(value.toFixed(3)) : value;
}
const GRAPH_KEYS: readonly QuickKey[] = [...GRAPH_CHOICES.map((choice) => choice.key), DROPOUTS.key];

// A cap brought into its setting (F-OPS-18): 16–320 kbps, the nearest MP3 sample rate, 1–2 channels.
function clampCap(key: CapKey, raw: number): number {
  const value = Math.round(raw);
  if (key === "size_reduction_sample_rate_hz") {
    return SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.reduce((best, rate) => (Math.abs(rate - value) < Math.abs(best - value) ? rate : best));
  }
  const [low, high] = key === "size_reduction_bitrate_kbps" ? SIZE_REDUCTION_BITRATE_KBPS_RANGE : SIZE_REDUCTION_CHANNELS_RANGE;
  return Math.min(high, Math.max(low, value));
}

// The popovers that pick one value from a list (F-TB-09, F-TB-11): the original's texts. A run button
// does what the split's primary button does.
interface ChoiceSpec {
  key: "output_format" | "share_target" | "size_reduction_mode" | "denoise_algorithm" | "pause_aggressiveness" | "pitch_hum_mode";
  description: string;
  video?: string;
  options: ReadonlyArray<readonly [string, string, string]>; // value, label, tooltip
  run: string;
}
const CHOICES: Readonly<Record<ChoiceKind, ChoiceSpec>> = {
  convert: {
    key: "output_format",
    description: "Converts to a different format.",
    video: VIDEOS.convert,
    options: FORMATS.map(([format, tooltip]) => [format, formatLabel(format), tooltip] as const),
    run: "Run",
  },
  share: {
    key: "share_target",
    description: "Share this file online. The link will be copied to the clipboard.",
    video: VIDEOS.share,
    options: [
      ["catbox", "Catbox", "Permanent public upload while the Catbox service keeps it available.\nUse this when you want a link that should last."],
      ["litterbox", "Litterbox (3 days)", "Temporary public upload that expires after about 3 days.\nUse this for quick sharing when the link does not need to last."],
    ],
    run: "Upload and copy link",
  },
  "reduce-size": {
    key: "size_reduction_mode",
    description: "Compresses to MP3 by reducing bitrate, sample rate, or channels when that is safe.",
    options: LEVELS.map(([mode, tooltip]) => [mode, levelLabel(mode), tooltip] as const),
    run: "Run",
  },
  denoise: {
    key: "denoise_algorithm",
    description: "Removes noise and sometimes music from the audio. Different algorithms work better for different kinds of noise.",
    video: VIDEOS.denoise,
    options: [
      ["standard", DENOISE_NAMES.standard, "General cleanup for everyday background noise.\nStart here for most recordings."],
      ["rnnoise", DENOISE_NAMES.rnnoise, "Light, fast speech denoise.\nUse it for hiss, fan noise, or low-power machines."],
      ["dpdfnet", DENOISE_NAMES.dpdfnet, "Stronger modern denoise with an aggressiveness control.\nUse it when Standard leaves too much noise."],
    ],
    run: "Run",
  },
  "remove-pauses": {
    key: "pause_aggressiveness",
    description: "Attempts to remove pauses between sentences.",
    video: VIDEOS.pauses,
    options: PAUSE_LEVELS.map(([level, tooltip]) => [level, levelLabel(level), tooltip] as const),
    run: "Run",
  },
  "pitch-hum": {
    key: "pitch_hum_mode",
    description: "Turns speech into a pitch-preserving hum by removing consonants and vowel differences. Useful for practicing intonation.",
    video: VIDEOS.hum,
    options: [
      ["direct", "Pitch-to-hum", "Fast mode that follows detected pitch directly."],
      ["pitch_tier", "PitchTier", "Uses Praat PitchTier resynthesis when available. More controlled, but slower."],
    ],
    run: "Hum it now",
  },
};

// DPDFNet's aggressiveness (F-TB-14, F-OPS-14).
const LIMIT = "dpdfnet_attn_limit_db";
const LIMITS: ReadonlyArray<readonly [QuickSettings[typeof LIMIT], SizeReductionMode, string]> = [
  [6, "gentle", "Light cleanup.\nUse when the recording is already clear and you want fewer artifacts."],
  [12, "normal", "Balanced cleanup.\nGood default when noise is present but the voice is still clear."],
  [18, "aggressive", "Strong cleanup.\nUse when noise is distracting, but expect a higher chance of metallic artifacts."],
];

// The popovers with a number: Speed and Volume (F-TB-16, F-TB-17) with the ranges of the original's Settings fields, and
// Play's pause between repeats (F-TB-06), and Record's countdown (F-TB-21).
type NumberKind = QuickKind | "play" | "record-voice";
interface NumberSpec {
  label: string;
  min: number;
  max: number;
  step: number;
  decimals: number;
  presets: readonly number[];
  unit: readonly [string, string]; // before and after the number field
  format: (value: number) => string;
}
const NUMBERS: Readonly<Record<NumberKind, NumberSpec>> = {
  speed: { label: "Speed factor", min: 1.01, max: 5, step: 0.01, decimals: 2, presets: [1.25, 1.5, 2, 3, 5], unit: ["x", ""], format: (value) => `x${value}` },
  volume: { label: "Volume step (dB)", min: 1, max: 40, step: 0.5, decimals: 2, presets: [3, 6, 15, 24, 40], unit: ["", "dB"], format: (value) => `${value} dB` },
  play: { label: TEXT.repeatPause, min: 0, max: 10, step: 0.1, decimals: 1, presets: [0, 0.5, 2, 10], unit: ["", "s"], format: (value) => `${value} s` },
  "record-voice": { label: "Voice recording countdown (s)", min: 0, max: 10, step: 1, decimals: 0, presets: [0, 3, 5], unit: ["", "s"], format: (value) => `${value}s` },
};
const COUNTDOWN = "voice_recording_countdown_seconds";
const numberKey = (kind: QuickKind | "record-voice") => (kind === "record-voice" ? COUNTDOWN : QUICK_KEY[kind]);
const ADVANCE = "chorusing_auto_advance_by_default";
const AFTER = "chorusing_auto_advance_repeats";
interface QuickSpec {
  description: string;
  video: string;
  runs: ReadonlyArray<readonly [EditOp, string]>;
}
const QUICK: Readonly<Record<QuickKind, QuickSpec>> = {
  speed: {
    description: "How much faster or slower to make the audio.",
    video: VIDEOS.speed,
    runs: [
      ["slower", "Make slower"],
      ["faster", "Make faster"],
    ],
  },
  volume: {
    description: "How much louder or quieter to make the audio.",
    video: VIDEOS.volume,
    runs: [
      ["volume-down", "Make quieter"],
      ["volume-up", "Make louder"],
    ],
  },
};

function clampNumber(spec: NumberSpec, value: number): number {
  return Math.min(spec.max, Math.max(spec.min, Number(value.toFixed(spec.decimals))));
}

function isNumberKind(kind: MenuKind): kind is NumberKind {
  return kind === "speed" || kind === "volume" || kind === "play" || kind === "record-voice";
}

const STYLE = POPOVER_STYLE + HELP_STYLE + TOOLTIP_STYLE + GRAPH_STYLE + SELECTION_TOOLBAR_STYLE + MARKERS_STYLE + RECORDING_STYLE;

interface OpenMenu {
  field: FieldControls;
  kind: MenuKind;
  node: HTMLElement;
  arrow: HTMLElement;
}

interface SourceInfo {
  filename: string;
  text: string | null; // null: Python has not answered yet
  error: boolean;
}

class SplitMenus implements Menus {
  private menu: OpenMenu | null = null;
  private saving: OpenMenu | null = null; // its save button was pressed; Python has not answered yet
  private readonly tooltips: Tooltips;
  // The Compress popover's line about each field's current file (F-TB-12); a new mount asks again.
  private info = new WeakMap<FieldControls, SourceInfo>();
  // Each shown graph area; a resize paints it again from its kept series (F-GRA-01).
  private graphs = new Map<FieldControls, FieldGraph>();
  private readonly voices: Voices;
  private prepared: { field: FieldControls; graph: FieldGraph } | null = null;
  private resized =
    typeof ResizeObserver === "undefined"
      ? null
      : new ResizeObserver((entries) => {
          for (const entry of entries) {
            for (const graph of this.graphs.values()) {
              if (graph.node.contains(entry.target)) graph.draw();
            }
          }
        });

  constructor(private readonly host: MenuHost) {
    this.voices = new Voices(host, (field) => this.graphs.get(field));
    // Anki switches its theme by these attributes; the canvas has the old theme's colour until it is painted again.
    const themed = new MutationObserver(() => {
      for (const graph of this.graphs.values()) graph.draw(true);
    });
    for (const node of [document.documentElement, document.body]) {
      themed.observe(node, { attributes: true, attributeFilter: ["class", "data-bs-theme"] });
    }
    document.addEventListener("keydown", (event) => this.onKeyDown(event), true);
    document.addEventListener("change", (event) => this.onChange(event));
    document.addEventListener("input", (event) => this.onInput(event));
    const place = (event: Event) => {
      if (this.menu && !(event.target instanceof Node && this.menu.node.contains(event.target))) this.place();
    };
    document.addEventListener("scroll", place, { capture: true, passive: true });
    window.addEventListener("resize", place, { passive: true });
    const style = document.createElement("style");
    style.textContent = STYLE;
    document.head.appendChild(style);
    this.tooltips = new Tooltips((node, title) => this.describe(node, title));
  }

  // What a control's tooltip says beside its own title: Play names a selection it would play, and a disabled control
  // the reason (F-STA-02).
  private describe(node: HTMLElement, title: string): readonly [string, string] {
    const field = this.host.fieldFor(node);
    const command = node.dataset.saeCommand;
    if (node.closest(".sae-selection-toolbar") && command === "play") title = field?.state === "playing" ? TEXT.pausePart : TEXT.playPart;
    else if (command === "play" && field && this.host.partial(field)) title = TEXT.playSelection;
    if (!(node as HTMLButtonElement).disabled) return [title, ""];
    const why = this.voices.reason(command);
    if (why) return [title, why];
    if (field?.root.dataset.busy === "true") return [title, TEXT.busy];
    if (command === "chorusing-back") return [title, TEXT.noBack];
    if (command === "chorusing-forward") return [title, TEXT.noForward];
    return [title, command === "undo" || command === "redo" ? `Nothing to ${command} yet` : ""];
  }

  help(field: FieldControls, toggle: HTMLElement): void {
    const open = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", String(!open));
    if (open) field.root.querySelector(".sae-help-body")?.remove();
    else toggle.after(helpBody(field.ord));
  }

  isOpen(): boolean {
    return this.menu !== null;
  }

  open(field: FieldControls, kind: MenuKind): void {
    const toggle = field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${kind}"]`);
    if (!toggle) return;
    this.tooltips.hide();
    const list = kind === "file" || kind === "undo" || kind === "redo";
    const node = h("div", {
      class: list ? "sae-menu" : "sae-menu sae-popover",
      role: list ? "menu" : "dialog",
      "aria-label": kind === "file" ? TEXT.files : toggle.getAttribute("aria-label") ?? "",
      "data-kind": kind,
    });
    const arrow = h("span", { class: "sae-menu-arrow" });
    toggle.after(node, arrow);
    toggle.setAttribute("aria-expanded", "true");
    this.menu = { field, kind, node, arrow };
    this.fill(this.menu);
    this.place();
    this.warm(this.menu);
    // The first field, or the chosen option.
    (node.querySelector<HTMLElement>('[role^=menuitem],input,[aria-checked="true"]') ?? node.querySelector<HTMLElement>("[role=radio]"))?.focus();
    this.tooltips.hide(); // the focused option's would cover the popover
  }

  // The engine loads the models the shown choices need while the user reads (P4).
  private warm(menu: OpenMenu): void {
    const ord = menu.field.ord;
    const models: NeuralModel[] = [];
    if (menu.kind === "denoise") models.push(this.host.quickValue(ord, "denoise_algorithm"));
    else if (menu.kind === "remove-pauses") {
      const detector = this.detector(ord);
      if (detector === "silero_vad") models.push(detector);
      if (this.host.quickValue(ord, PAUSE_KEYS[detector][3])) models.push("dpdfnet");
    }
    for (const model of models) this.host.send({ cmd: "warm", note: this.host.note, ord, model });
  }

  private detector(ord: number): PauseDetector {
    return this.host.quickValue(ord, "pause_detection_algorithm");
  }

  close(refocus: boolean): void {
    this.tooltips.hide();
    const menu = this.menu;
    if (!menu) return;
    this.menu = null;
    menu.node.remove();
    menu.arrow.remove();
    const toggle = this.toggleOf(menu);
    toggle?.setAttribute("aria-expanded", "false");
    if (refocus) toggle?.focus();
  }

  click(event: Event, target: Element | null): boolean {
    const menu = this.menu;
    if (!menu) return false;
    if (target && this.toggleOf(menu)?.contains(target)) return false; // the runtime's toggle closes it
    if (!target || !menu.node.contains(target)) {
      this.close(false);
      return false;
    }
    const button = target.closest<HTMLButtonElement>("button");
    if (!button || !menu.node.contains(button) || button.disabled) return true;
    event.preventDefault();
    const field = menu.field;
    const host = this.host;
    if (button.dataset.saePreset !== undefined) {
      this.setNumber(menu, Number(button.dataset.saePreset), null);
    } else if (button.dataset.saeGraphChoice !== undefined) {
      // A Graph option is the field's own until Draw or Graph uses it (F-GRA-11): it draws nothing itself.
      const [key, value] = button.dataset.saeGraphChoice.split("=");
      host.setLocal(field.ord, key as QuickKey, value as never);
      this.syncGraph(menu);
      this.graphs.get(field)?.syncSettings(host);
    } else if (button.dataset.saeGraphDraw !== undefined) {
      this.close(false);
      host.analyze(field, true);
    } else if (button.dataset.saeChoice !== undefined && isChoice(menu.kind)) {
      const choice = button.dataset.saeChoice;
      if (menu.kind === "reduce-size") {
        const level = SIZE_REDUCTION_LEVELS[choice as SizeReductionMode];
        this.setCompress(field.ord, {
          size_reduction_mode: choice as SizeReductionMode,
          size_reduction_bitrate_kbps: level.bitrate_kbps,
          size_reduction_sample_rate_hz: level.sample_rate_hz,
          size_reduction_channels: level.channels,
        });
      } else if (menu.kind === "remove-pauses") {
        const detector = this.detector(field.ord);
        const keys = PAUSE_KEYS[detector];
        const cleaned = this.host.quickValue(field.ord, keys[3]);
        const preset = pausePreset(detector, choice as PauseAggressiveness);
        this.setPauses(field.ord, { pause_aggressiveness: choice as PauseAggressiveness, ...Object.fromEntries(keys.map((key, index) => [key, preset[index]])) });
        if (preset[3] && !cleaned) this.warm(menu);
      } else {
        host.setLocal(field.ord, CHOICES[menu.kind].key, choice as never);
        this.warm(menu);
      }
      host.syncTitles(field);
      this.syncChoice(menu);
    } else if (button.dataset.saeDetector !== undefined) {
      this.setPauses(field.ord, { pause_detection_algorithm: button.dataset.saeDetector as PauseDetector });
      const before = menu.node.querySelector<HTMLDetailsElement>("details")!;
      const now = this.pauseNumbers(menu);
      now.open = before.open;
      before.replaceWith(now);
      this.syncChoice(menu);
      this.warm(menu);
      this.place();
    } else if (button.dataset.saeLimit !== undefined) {
      host.setLocal(field.ord, LIMIT, Number(button.dataset.saeLimit) as never);
      this.syncChoice(menu);
    } else if (button.dataset.saeSave !== undefined) {
      this.saving = menu;
      host.send({ cmd: "defaults", note: host.note, ord: field.ord, values: this.defaultsOf(menu) });
    } else if (isEdit(button.dataset.saeRun)) {
      host.startEdit(field, button.dataset.saeRun);
    } else if (isChoice(button.dataset.saeRun)) {
      host.runChoice(field, button.dataset.saeRun);
    } else if (button.dataset.saeRun === "preset") {
      host.runPreset(field);
    } else if (button.dataset.saeRun === "play") {
      this.close(false);
      host.playPause(field);
    } else if (button.dataset.saeFile !== undefined) {
      this.close(true);
      host.pickFile(field, Number(button.dataset.saeFile));
    } else {
      const history = button.dataset.saeHistory;
      if (history === "undo" || history === "redo") {
        this.close(false);
        host.sendHistory(field, history, Number(button.dataset.saeSteps));
      }
    }
    return true;
  }

  refresh(): void {
    const menu = this.menu;
    if (menu && this.saving === menu) this.showSaved(menu);
    this.saving = null;
    if (menu && isNumberKind(menu.kind)) this.syncNumber(menu);
    else if (menu && isChoice(menu.kind)) this.syncChoice(menu);
    else if (menu?.kind === "graph") this.syncGraph(menu);
    for (const graph of this.graphs.values()) graph.syncSettings(this.host);
  }

  prepareGraph(field: FieldControls): void {
    if (!this.graphs.has(field)) this.prepared = { field, graph: new FieldGraph(field, this.host) };
  }

  graph(field: FieldControls): void {
    let graph = this.graphs.get(field);
    if (!graph) {
      graph = this.prepared?.field === field ? this.prepared.graph : new FieldGraph(field, this.host);
      this.prepared = null;
      graph.attach();
      this.graphs.set(field, graph);
      this.resized?.observe(graph.node);
    }
    this.voices.redrawn(field);
    if (field.track) graph.show(field.track);
    else graph.clear();
  }

  dropGraph(field: FieldControls): void {
    this.voices.drop(field);
    if (this.prepared?.field === field) this.prepared = null;
    const graph = this.graphs.get(field);
    if (!graph) return;
    this.graphs.delete(field);
    this.resized?.unobserve(graph.node);
    graph.node.remove();
    graph.dispose();
  }

  graphState(field: FieldControls): GraphState | null {
    const state = this.graphs.get(field)?.state();
    return state ? { ...state, take: this.voices.state(field) } : null;
  }

  setCursor(field: FieldControls, ms: number): void {
    this.graphs.get(field)?.setCursor(ms);
  }

  progress(field: FieldControls, ms: number | null): void {
    this.graphs.get(field)?.progress(ms);
  }

  seekable(url: string): Promise<string | null> {
    return seekableCopy(url);
  }

  countdown(field: FieldControls, seconds: number): void {
    this.graphs.get(field)?.countdown(seconds);
  }

  setViewport(field: FieldControls, startMs: number, endMs: number): void {
    this.graphs.get(field)?.setViewport(startMs, endMs);
  }

  step(field: FieldControls, direction: "previous" | "next"): void {
    this.graphs.get(field)?.step(direction);
  }

  syncButtons(field: FieldControls): void {
    this.voices.sync(field);
    const graph = this.graphs.get(field);
    if (graph) graph.syncSteps();
    else field.root.querySelectorAll<HTMLButtonElement>('[data-sae-command^="chorusing-"]:enabled').forEach((node) => (node.disabled = true));
  }

  record(field: FieldControls, command: TakeCommand): void {
    this.voices.press(field, command);
  }

  recording(field: FieldControls, event: RecordingEvent | TakeEvent): void {
    this.voices.receive(field, event);
  }

  stopTake(field: FieldControls): void {
    this.voices.stopTake(field);
  }

  advance(field: FieldControls): boolean {
    return this.graphs.get(field)?.advance() ?? false;
  }

  setCursorAtClientX(field: FieldControls, clientX: number): { cursorMs: number; cursorX: number } | null {
    return this.graphs.get(field)?.setCursorAtClientX(clientX) ?? null;
  }

  historyChanged(field: FieldControls): void {
    if (this.menu?.field === field && (this.menu.kind === "undo" || this.menu.kind === "redo")) this.fill(this.menu);
  }

  sourceInfo(field: FieldControls, event: SourceInfoEvent): void {
    const info = this.info.get(field);
    if (!info || info.filename !== field.filename) return;
    info.text = event.text;
    info.error = event.error;
    this.showSourceInfo(field);
  }

  private toggleOf(menu: OpenMenu): HTMLButtonElement | null {
    return menu.field.root.querySelector<HTMLButtonElement>(`[data-sae-menu="${menu.kind}"]`);
  }

  private place(): void {
    const toggle = this.menu && this.toggleOf(this.menu);
    if (this.menu && toggle) placePopover(this.menu.node, this.menu.arrow, toggle);
  }

  private fill(menu: OpenMenu): void {
    const field = menu.field;
    const kind = menu.kind;
    if (kind === "speed" || kind === "volume") {
      this.fillQuick(menu, kind);
    } else if (isChoice(kind)) {
      this.fillChoice(menu, kind);
    } else if (kind === "graph") {
      this.fillGraph(menu);
    } else if (kind === "play") {
      this.fillPlay(menu);
    } else if (kind === "record-voice") {
      const { field: number, scale } = this.numberParts(menu, kind);
      menu.node.replaceChildren(
        this.head(NUMBERS[kind].label, `sae-split-${field.ord}-${kind}-save-default`, number),
        this.description("Choose how many seconds to count down before recording starts.", VIDEOS.recordVoice),
        ...scale,
      );
      this.syncNumber(menu);
    } else if (kind === "preset") {
      this.fillPreset(menu);
    } else if (kind === "file") {
      // The picker (SPEC C8): each file with its position; the picked one is checked.
      const files = field.files.map((name, index) => {
        const picked = String(index === field.file);
        return button({ class: "sae-menu-item", role: "menuitemradio", "aria-checked": picked, "data-sae-file": String(index) }, `${index + 1} ${name}`);
      });
      menu.node.replaceChildren(...files);
    } else {
      const steps = field.history[kind].map((label, index) =>
        button({ class: "sae-menu-item", role: "menuitem", "data-sae-history": kind, "data-sae-steps": String(index + 1) }, label),
      );
      menu.node.replaceChildren(...steps);
    }
  }

  // A popover's title row, with what belongs beside the title and the button that makes its values the defaults (F-SPL-04).
  private head(title: string, saveId: string, beside: HTMLElement | null = null): HTMLElement {
    const save = button({ class: "sae-pop-button sae-pop-save", "data-sae-save": "", "data-testid": saveId, title: TEXT.saveDefaults, "aria-label": TEXT.saveDefaults });
    save.innerHTML = icon("save");
    return h("div", { class: "sae-pop-head" }, h("strong", {}, title), beside, save);
  }

  private description(text: string, video?: string): HTMLElement {
    return h("p", { class: "sae-pop-desc" }, text, ...(video ? [" ", link(video, "See video")] : []));
  }

  private run(menu: OpenMenu, value: string, text: string, title = ""): HTMLButtonElement {
    const id = `sae-split-${menu.field.ord}-${menu.kind}-run-${value}`;
    return button({ class: "sae-pop-button sae-pop-run", "data-sae-run": value, "data-testid": id, ...(title && { title }) }, text);
  }

  // A number popover's field with its unit, and its slider with the range's ends and the presets.
  private numberParts(menu: OpenMenu, kind: NumberKind): { field: HTMLElement; scale: HTMLElement[] } {
    const spec = NUMBERS[kind];
    const id = (name: string): string => `sae-split-${menu.field.ord}-${kind}-${name}`;
    const input = (type: "number" | "range", name: string) =>
      h("input", { type, min: String(spec.min), max: String(spec.max), step: String(spec.step), "aria-label": spec.label, "data-sae-number": name, "data-testid": id(name) });
    const presets = spec.presets.map((preset) =>
      button({ class: "sae-pop-button", "data-sae-preset": String(preset), "data-testid": id(`preset-${preset}`) }, spec.format(preset)),
    );
    return {
      field: h("span", { class: "sae-pop-number" }, spec.unit[0] || null, input("number", "value"), spec.unit[1] || null),
      scale: [
        slider(input("range", "slider")),
        h("div", { class: "sae-pop-range" }, h("span", {}, spec.format(spec.min)), h("span", {}, spec.format(spec.max))),
        h("div", { class: "sae-pop-row" }, ...presets),
      ],
    };
  }

  // The Speed or Volume popover: a number field, a slider, presets, run buttons and Promote (F-SPL-01..04).
  private fillQuick(menu: OpenMenu, kind: QuickKind): void {
    const spec = QUICK[kind];
    const { field, scale } = this.numberParts(menu, kind);
    const runs = spec.runs.filter(([op]) => menu.field.root.querySelector(`[data-sae-command="${op}"]`)).map(([op, text]) => this.run(menu, op, text));
    menu.node.replaceChildren(
      this.head(TITLES[kind], `sae-split-${menu.field.ord}-${kind}-save-default`, field),
      this.description(spec.description, spec.video),
      ...scale,
      h("div", { class: "sae-pop-runs" }, ...runs),
    );
    this.syncNumber(menu);
  }

  // The Play popover (F-TB-06, F-PLY-02): Repeat and the pause between repeats, the field's own until saved as defaults.
  private fillPlay(menu: OpenMenu): void {
    const ord = menu.field.ord;
    const { field, scale } = this.numberParts(menu, "play");
    const repeat = h("input", { type: "checkbox", "data-sae-repeat": "", "data-testid": `sae-split-${ord}-play-repeat` });
    repeat.checked = menu.field.repeat;
    const advance = h("input", { type: "checkbox", "data-sae-advance": "", "data-testid": `sae-split-${ord}-play-auto-advance` });
    const after = h("input", {
      type: "number",
      min: "1",
      max: "20",
      step: "1",
      "aria-label": TEXT.advanceAfter,
      "data-sae-after": "",
      "data-testid": `sae-split-${ord}-play-auto-advance-repeats`,
    });
    menu.node.replaceChildren(
      this.head("Play", `sae-split-${ord}-play-save-default`),
      this.description(TEXT.playDescription, VIDEOS.play),
      h("label", { class: "sae-pop-check", title: `${TEXT.repeat}\n${TEXT.repeatTitle}` }, repeat, TEXT.repeat),
      h("div", { class: "sae-pop-head" }, h("label", {}, TEXT.repeatPause), field),
      ...scale,
      h("label", { class: "sae-pop-check" }, advance, TEXT.autoAdvance),
      h("div", { class: "sae-pop-head" }, h("label", {}, TEXT.advanceAfter), h("span", { class: "sae-pop-number" }, after, "x")),
      h("div", { class: "sae-pop-runs" }, this.run(menu, "play", TEXT.playAudio, TEXT.playTitle)),
    );
    this.syncNumber(menu);
    this.syncAdvance(menu);
  }

  // Auto-advance needs Repeat: without it the field keeps its choice, shown off (F-CHO-04).
  private syncAdvance(menu: OpenMenu, typing = false): void {
    const { ord, repeat } = menu.field;
    const advance = menu.node.querySelector<HTMLInputElement>("[data-sae-advance]")!;
    const after = menu.node.querySelector<HTMLInputElement>("[data-sae-after]")!;
    advance.disabled = after.disabled = !repeat;
    advance.checked = repeat && this.host.quickValue(ord, ADVANCE);
    if (!typing) after.value = String(this.host.quickValue(ord, AFTER));
  }

  private setAfter(menu: OpenMenu, control: HTMLInputElement, typing: boolean): void {
    const raw = Math.round(Number(control.value));
    if (control.value.trim() !== "" && Number.isFinite(raw)) this.host.setLocal(menu.field.ord, AFTER, Math.max(1, Math.min(20, raw)));
    this.syncAdvance(menu, typing);
  }

  // Options to pick one of; ``data`` names the attribute that holds each one's value.
  private options(label: string, data: string, options: ReadonlyArray<readonly [string, string, string, string]>): HTMLElement {
    const nodes = options.map(([value, text, title, testid]) =>
      button({ class: "sae-pop-button", role: "radio", "aria-checked": "false", [data]: value, "data-testid": testid, title }, text),
    );
    return h("div", { class: "sae-pop-row", role: "radiogroup", "aria-label": label }, ...nodes);
  }

  // A pick-one popover: the values with the field's own checked, Promote and a run button (F-SPL-01, F-SPL-04).
  private fillChoice(menu: OpenMenu, kind: ChoiceKind): void {
    const spec = CHOICES[kind];
    const id = (name: string): string => `sae-split-${menu.field.ord}-${kind}-${name}`;
    const options = spec.options.map(([value, label, title]) => [value, label, title, id(`preset-${value}`)] as const);
    menu.node.replaceChildren(
      this.head(TITLES[kind], id("save-default")),
      this.description(spec.description, spec.video),
      this.options(TITLES[kind], "data-sae-choice", options),
      ...(kind === "reduce-size"
        ? [this.advanced(menu)]
        : kind === "denoise"
          ? [this.limits(menu)]
          : kind === "remove-pauses"
            ? [this.detectors(menu), this.pauseNumbers(menu)]
            : []),
      h("div", { class: "sae-pop-runs" }, this.run(menu, kind, spec.run)),
    );
    this.syncChoice(menu);
  }

  // The Preset popover (F-TB-10): which saved preset the button runs, until the note changes.
  private fillPreset(menu: OpenMenu): void {
    const { field } = menu;
    const options = this.host.presets.map(({ name }, index) => h("option", { value: String(index) }, name));
    const select = h("select", { "data-testid": `sae-split-${field.ord}-preset-select` }, ...options) as HTMLSelectElement;
    select.value = String(field.preset);
    select.addEventListener("change", () => {
      field.preset = Number(select.value);
      this.host.syncTitles(field);
    });
    menu.node.replaceChildren(
      h("div", { class: "sae-pop-head" }, h("strong", {}, "Preset")),
      h("label", { class: "sae-pop-preset" }, "Preset", select),
      h("div", { class: "sae-pop-runs" }, this.run(menu, "preset", "Preset")),
    );
  }

  private limits(menu: OpenMenu): HTMLElement {
    const title = "DPDFNet Aggressiveness";
    const id = `sae-split-${menu.field.ord}-denoise-dpdfnet-aggressiveness`;
    const options = LIMITS.map(([limit, level, tooltip]) => [String(limit), levelLabel(level), tooltip, `${id}-${limit}`] as const);
    const row = this.options(title, "data-sae-limit", options);
    row.dataset.testid = id;
    return h("section", { class: "sae-pop-group sae-pop-field sae-pop-extra" }, h("h4", {}, title), row);
  }

  private detectors(menu: OpenMenu): HTMLElement {
    const title = "Pause detection";
    const id = `sae-split-${menu.field.ord}-remove-pauses-pause-detection-algorithm`;
    const options = DETECTORS.map(([value, label, tooltip]) => [value, label, tooltip, `${id}-${value}`] as const);
    const row = this.options(title, "data-sae-detector", options);
    row.dataset.testid = id;
    return h("section", { class: "sae-pop-group sae-pop-field" }, h("h4", {}, title), row);
  }

  // The Graph popover (F-TB-07, F-GRA-11): what the analysis should know of the speaker and the recording,
  // the hole bridging, Draw and Promote, as the original's.
  private fillGraph(menu: OpenMenu): void {
    const group = (title: string, note: string, body: HTMLElement) =>
      h("section", { class: "sae-pop-group" }, h("h4", {}, title), note ? h("p", { class: "sae-pop-desc" }, note) : null, body);
    const groups = GRAPH_CHOICES.map((choice) => {
      const options = choice.options.map(
        ([value, label, title]) => [`${choice.key}=${value}`, label, title, `sae-graph-${choice.slug}-${value}`] as const,
      );
      return group(choice.title, choice.note, this.options(choice.title, "data-sae-graph-choice", options));
    });
    const dropouts = h("input", {
      type: "range",
      min: String(DROPOUTS.min),
      max: String(DROPOUTS.max),
      step: String(DROPOUTS.step),
      "aria-label": GRAPH_TEXT.connect,
      "data-sae-graph-slider": "",
      "data-testid": "sae-graph-connect-dropouts-slider",
    });
    const draw = button({ class: "sae-pop-button sae-pop-run", "data-sae-graph-draw": "", "data-testid": "sae-graph-draw", title: GRAPH_TEXT.drawTitle }, GRAPH_TEXT.draw);
    menu.node.replaceChildren(
      this.head("Graph", "sae-graph-save-default"),
      this.description(GRAPH_TEXT.description, VIDEOS.graph),
      ...groups,
      group(GRAPH_TEXT.connect, GRAPH_TEXT.connectNote, slider(dropouts)),
      h("div", { class: "sae-pop-runs" }, draw),
    );
    this.syncGraph(menu);
  }

  private syncGraph(menu: OpenMenu): void {
    const ord = menu.field.ord;
    menu.node.querySelectorAll<HTMLElement>("[data-sae-graph-choice]").forEach((node) => {
      const [key, value] = (node.dataset.saeGraphChoice as string).split("=");
      node.setAttribute("aria-checked", String(this.host.quickValue(ord, key as QuickKey) === value));
    });
    const value = this.host.quickValue(ord, DROPOUTS.key);
    const slider = menu.node.querySelector<HTMLInputElement>("[data-sae-graph-slider]");
    if (slider) slider.value = String(value);
    if (slider) syncPin(slider, `${value} ms`);
  }

  // A graph-area control (F-GRA-03): the field's own value, and a shown graph drawn again with it at once.
  private onGraphControl(control: HTMLInputElement | HTMLSelectElement, ended: boolean): boolean {
    const key = control.dataset.saeGraphKey as QuickKey | undefined;
    if (!key) return false;
    const entry = Array.from(this.graphs).find(([, graph]) => graph.node.contains(control));
    if (!entry) return true;
    const [field] = entry;
    let value: string | number = control.value;
    if (key === DROPOUTS.key) {
      if (control.value.trim() === "" || !Number.isFinite(Number(control.value))) {
        if (ended) control.value = String(this.host.quickValue(field.ord, key));
        return true;
      }
      value = clampDropouts(Number(control.value));
      if (ended) control.value = String(value);
    }
    if (this.host.quickValue(field.ord, key) === value) return true;
    this.host.setLocal(field.ord, key, value as never);
    entry[1].syncSettings(this.host);
    this.host.analyze(field, false);
    return true;
  }

  // Compress's Advanced Params: the source's current values, then the caps (F-TB-12). Closed at first, as
  // the original's; opening it asks Python for the source once per file.
  private advanced(menu: OpenMenu): HTMLDetailsElement {
    const id = (name: string): string => `sae-split-${menu.field.ord}-reduce-size-size-reduction-${name}`;
    const cap = (key: CapKey, name: string, text: string, help: string, control: HTMLElement, body: HTMLElement = control) =>
      h("label", { class: "sae-cap" }, this.capLabel(key, id(name), text, help, control), body);
    const [low, high] = SIZE_REDUCTION_BITRATE_KBPS_RANGE;
    const bitrate = h("input", { type: "number", min: String(low), max: String(high), step: "1" });
    const select = (options: ReadonlyArray<readonly [number, string]>) => h("select", {}, ...options.map(([value, text]) => new Option(text, String(value))));
    const rates = select(SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.map((rate) => [rate, `${rate} Hz`] as const));
    const channels = select([[1, "Mono"], [2, "Stereo"]]);
    const info = h("p", { class: "sae-pop-desc sae-source-info" });
    info.hidden = true;
    const details = h(
      "details",
      { class: "sae-advanced", "data-testid": id("advanced-params") },
      h("summary", {}, "Advanced Params"),
      info,
      h(
        "div",
        { class: "sae-caps" },
        cap("size_reduction_bitrate_kbps", "bitrate-kbps", "Bitrate cap (kbps)", TEXT.bitrateHelp, bitrate, h("span", { class: "sae-pop-number" }, bitrate, "kbps")),
        cap("size_reduction_sample_rate_hz", "sample-rate-hz", "Sample rate cap (Hz)", TEXT.sampleRateHelp, rates),
        cap("size_reduction_channels", "channels", "Channel cap", TEXT.channelsHelp, channels),
      ),
    );
    // `toggle` does not bubble, so it gets its own listener.
    details.addEventListener("toggle", () => {
      if (details.open) this.requestSourceInfo(menu.field);
      if (this.menu === menu) this.place(); // it grew or shrank
    });
    return details;
  }

  // An advanced setting's name with its help, and what its control sets.
  private capLabel(key: CapKey | PauseNumberKey | PreprocessKey, testId: string, text: string, help: string, control: HTMLElement): HTMLElement {
    control.dataset.saeCap = key;
    control.dataset.testid = testId;
    const mark = h("span", { class: "sae-cap-help", title: help });
    mark.innerHTML = icon("circle-help");
    return h("span", {}, text, mark);
  }

  // Shorten Pauses' Advanced Params (F-TB-13): what counts as a pause, and whether a cleaned copy is searched for them.
  private pauseNumbers(menu: OpenMenu): HTMLDetailsElement {
    const id = (name: string): string => `sae-split-${menu.field.ord}-remove-pauses-pause-${name}`;
    const detector = this.detector(menu.field.ord);
    const keys = PAUSE_KEYS[detector];
    const numbers = pauseNumbersOf(detector).map(({ slug, label, help, range, step, unit }, index) => {
      const key = keys[index] as PauseNumberKey;
      const input = h("input", { type: "number", min: String(range[0]), max: String(range[1]), step: String(step) });
      return h("label", { class: "sae-cap" }, this.capLabel(key, id(slug), label, help, input), h("span", { class: "sae-pop-number" }, input, unit));
    });
    const box = h("input", { type: "checkbox" });
    const help = "Runs denoise before detection only. Pause cuts are still rendered from the original audio, so this helps analysis without changing the kept sound.";
    const cleaned = h("label", { class: "sae-cap sae-cap-check" }, box, this.capLabel(keys[3], id("preprocess-denoise"), "Preprocess with denoise", help, box));
    const details = h(
      "details",
      { class: "sae-advanced", "data-testid": id("advanced-params") },
      h("summary", {}, "Advanced Params"),
      h("div", { class: "sae-caps" }, ...numbers, cleaned),
    );
    details.addEventListener("toggle", () => {
      if (this.menu === menu) this.place(); // it grew or shrank
    });
    return details;
  }

  private requestSourceInfo(field: FieldControls): void {
    if (field.filename === null) return;
    if (this.info.get(field)?.filename !== field.filename) {
      this.info.set(field, { filename: field.filename, text: null, error: false });
      this.host.send({ cmd: "source-info", note: this.host.note, ord: field.ord, file: field.file });
    }
    this.showSourceInfo(field);
  }

  private showSourceInfo(field: FieldControls): void {
    const menu = this.menu;
    const node = menu?.field === field ? menu.node.querySelector<HTMLElement>(".sae-source-info") : null;
    const info = this.info.get(field);
    if (!node || !info || info.filename !== field.filename) return;
    const state = info.text === null ? "-loading" : info.error ? "-error" : "";
    node.hidden = false;
    node.textContent = info.text ?? TEXT.sourceInfoLoading;
    node.dataset.testid = `sae-split-${field.ord}-reduce-size-size-reduction-source-metadata${state}`;
    this.place();
  }

  // Everything a popover sets, for Python to save (F-SPL-04).
  private defaultsOf(menu: OpenMenu): Extract<BridgeCommand, { cmd: "defaults" }>["values"] {
    const { field, kind } = menu;
    if (kind === "play") {
      const advance = field.repeat && this.host.quickValue(field.ord, ADVANCE);
      return { repeat_playback_by_default: field.repeat, repeat_pause_seconds: field.pause, [ADVANCE]: advance, [AFTER]: this.host.quickValue(field.ord, AFTER) };
    }
    const keys: readonly QuickKey[] =
      kind === "reduce-size" ? COMPRESS_KEYS : kind === "graph" ? GRAPH_KEYS : kind === "denoise" ? ["denoise_algorithm", LIMIT] : kind === "remove-pauses" ? ALL_PAUSE_KEYS : [isChoice(kind) ? CHOICES[kind].key : numberKey(kind as QuickKind)];
    return Object.fromEntries(keys.map((key) => [key, this.host.quickValue(field.ord, key)]));
  }

  private showSaved(menu: OpenMenu): void {
    const save = menu.node.querySelector("[data-sae-save]");
    save?.classList.add("saved");
    setTimeout(() => save?.classList.remove("saved"), SAVED_MS);
  }

  // A Compress cap the user sets makes the whole level and caps the field's own, as the original's
  // sizeReductionEdited did: new defaults then leave all four alone (F-SPL-06).
  private setCompress(ord: number, values: Partial<Pick<QuickSettings, (typeof COMPRESS_KEYS)[number]>>): void {
    for (const key of COMPRESS_KEYS) this.host.setLocal(ord, key, (values[key] ?? this.host.quickValue(ord, key)) as never);
  }

  // The same for Shorten Pauses' level and numbers (the original's pauseEdited).
  private setPauses(ord: number, values: Partial<Pick<QuickSettings, (typeof ALL_PAUSE_KEYS)[number]>>): void {
    for (const key of ALL_PAUSE_KEYS) this.host.setLocal(ord, key, (values[key] ?? this.host.quickValue(ord, key)) as never);
  }

  // The checked value, the advanced settings, and the run button's tooltip: the primary button's (F-TB-11).
  private syncChoice(menu: OpenMenu): void {
    const kind = menu.kind as ChoiceKind;
    const value = this.host.quickValue(menu.field.ord, CHOICES[kind].key);
    menu.node.querySelectorAll<HTMLElement>("[data-sae-choice]").forEach((node) => {
      node.setAttribute("aria-checked", String(node.dataset.saeChoice === value));
    });
    menu.node.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-sae-cap]").forEach((node) => {
      const setting = this.host.quickValue(menu.field.ord, node.dataset.saeCap as QuickKey);
      if (typeof setting === "boolean") (node as HTMLInputElement).checked = setting;
      else node.value = String(setting);
    });
    menu.node.querySelectorAll<HTMLElement>("[data-sae-detector]").forEach((node) => {
      node.setAttribute("aria-checked", String(node.dataset.saeDetector === this.detector(menu.field.ord)));
    });
    const extra = menu.node.querySelector<HTMLElement>(".sae-pop-extra");
    if (extra) {
      extra.hidden = value !== "dpdfnet";
      const limit = this.host.quickValue(menu.field.ord, LIMIT);
      extra.querySelectorAll<HTMLElement>("[data-sae-limit]").forEach((node) => {
        node.setAttribute("aria-checked", String(Number(node.dataset.saeLimit) === limit));
      });
      if (this.menu === menu) this.place(); // it grew or shrank
    }
    const run = menu.node.querySelector<HTMLElement>("[data-sae-run]");
    if (!run) return;
    if (kind === "convert") run.title = convertTitle(value as ConvertFormat);
    else if (kind === "reduce-size") run.title = compressTitle(value as SizeReductionMode);
    else if (kind === "denoise") run.title = denoiseTitle(value as DenoiseAlgorithm);
    else run.title = kind === "remove-pauses" ? PAUSES_TITLE : kind === "pitch-hum" ? HUM_TITLE : SHARE_TITLE;
  }

  private numberOf(menu: OpenMenu): number {
    return menu.kind === "play" ? menu.field.pause : this.host.quickValue(menu.field.ord, numberKey(menu.kind as QuickKind));
  }

  // Shows the field's value in the popover's controls, except ``typing``, which keeps what the user typed.
  private syncNumber(menu: OpenMenu, typing: HTMLInputElement | null = null): void {
    const value = this.numberOf(menu);
    menu.node.querySelectorAll<HTMLInputElement>("[data-sae-number]").forEach((input) => {
      if (input !== typing) input.value = String(value);
      if (input.type === "range") syncPin(input, NUMBERS[menu.kind as NumberKind].format(value));
    });
    menu.node.querySelectorAll<HTMLElement>("[data-sae-preset]").forEach((node) => {
      node.setAttribute("aria-pressed", String(Number(node.dataset.saePreset) === value));
    });
  }

  private setNumber(menu: OpenMenu, raw: number, typing: HTMLInputElement | null): void {
    if (!Number.isFinite(raw)) return;
    const kind = menu.kind as NumberKind;
    const value = clampNumber(NUMBERS[kind], raw);
    if (kind === "play") this.host.setPause(menu.field, value);
    else this.host.setLocal(menu.field.ord, numberKey(kind), value);
    this.syncNumber(menu, typing);
  }

  private onInput(event: Event): void {
    const input = event.target instanceof HTMLInputElement ? event.target : null;
    if (input && this.onGraphControl(input, false)) return;
    const menu = this.menu;
    if (input?.dataset.saeGraphSlider !== undefined && menu?.node.contains(input)) {
      this.host.setLocal(menu.field.ord, DROPOUTS.key, clampDropouts(Number(input.value)));
      this.syncGraph(menu);
      return;
    }
    if (input?.dataset.saeAfter !== undefined && menu?.node.contains(input)) {
      this.setAfter(menu, input, true);
      return;
    }
    if (!input || input.dataset.saeNumber === undefined || !menu?.node.contains(input) || input.value.trim() === "") return;
    this.setNumber(menu, Number(input.value), input);
  }

  private onChange(event: Event): void {
    const menu = this.menu;
    const control = event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement ? event.target : null;
    if (control && this.onGraphControl(control, true)) return;
    if (!menu || !control || !menu.node.contains(control)) return;
    const key = control.dataset.saeCap as CapKey | undefined;
    if (key) {
      const raw = Number(control.value);
      const ord = menu.field.ord;
      const detector = this.detector(ord);
      const index = (PAUSE_KEYS[detector] as readonly string[]).indexOf(key);
      if (index === 3) {
        this.setPauses(ord, { [key]: (control as HTMLInputElement).checked });
        this.warm(menu);
      } else if (Number.isFinite(raw) && control.value.trim() !== "") {
        if (menu.kind === "remove-pauses") this.setPauses(ord, { [key]: pauseNumber(pauseNumbersOf(detector)[index]!, raw) });
        else this.setCompress(ord, { [key]: clampCap(key, raw) });
      }
      this.syncChoice(menu);
      return;
    }
    if (control.dataset.saeNumber !== undefined) {
      if (control.value.trim() !== "") this.setNumber(menu, Number(control.value), null);
      else this.syncNumber(menu); // typing ended: show the value it kept
    } else if (control.dataset.saeRepeat !== undefined) {
      menu.field.repeat = (control as HTMLInputElement).checked;
      this.syncAdvance(menu);
    } else if (control.dataset.saeAdvance !== undefined) {
      this.host.setLocal(menu.field.ord, ADVANCE, (control as HTMLInputElement).checked);
    } else if (control.dataset.saeAfter !== undefined) this.setAfter(menu, control as HTMLInputElement, false);
  }

  private onKeyDown(event: KeyboardEvent): void {
    const menu = this.menu;
    if (!menu) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      this.close(true);
      return;
    }
    const items = Array.from(menu.node.querySelectorAll<HTMLElement>("[role^=menuitem],[role=radio]"));
    const index = items.indexOf(document.activeElement as HTMLElement);
    // Arrows step a number and pick in a select.
    if (index < 0 && (document.activeElement instanceof HTMLInputElement || document.activeElement instanceof HTMLSelectElement)) return;
    const next =
      event.key === "ArrowDown" ? index + 1 : event.key === "ArrowUp" ? index - 1 : event.key === "Home" ? 0 : event.key === "End" ? -1 : null;
    if (next === null || !items.length) return;
    event.preventDefault();
    items[(next + items.length) % items.length].focus();
  }
}

const createMenus: MenusFactory = (host) => new SplitMenus(host);
(window as Window & { __snappyLazy?: MenusFactory }).__snappyLazy = createMenus;
