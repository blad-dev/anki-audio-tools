// editor-lazy.js: the split buttons' menus and popovers, the tooltips and the Help panel (SPEC §5.3, P12).
// editor-core.js fetches this file when the pointer or focus first reaches a toolbar and keeps it for every later note.
// It registers a factory; the runtime hands it a MenuHost, and everything else stays in the runtime.
import type {
  BridgeCommand,
  ConvertFormat,
  Copied,
  DenoiseAlgorithm,
  EditOp,
  MountData,
  NeuralModel,
  PauseAggressiveness,
  PauseDetector,
  QuickKey,
  QuickSettings,
  RecordingEvent,
  SizeReductionMode,
  SourceInfoEvent,
  TakeEvent,
  KeyCommand,
  ToolbarCommand,
} from "../shared/contracts";
import {
  SIZE_REDUCTION_BITRATE_KBPS_RANGE,
  SIZE_REDUCTION_LEVELS,
  SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES,
} from "../shared/contracts";
import { BUTTONS } from "./buttons";
import { Commands } from "./commands";
import { showSounds } from "./caret";
import { seekableCopy } from "./seekable";
import { DROPOUTS, FieldGraph, GRAPH_CHOICES, GRAPH_STYLE, GRAPH_TEXT, clampDropouts } from "./graph";
import { HELP_STYLE, helpBody } from "./help";
import { icon } from "./icons";
import { VIDEOS } from "./links";
import { POPOVER_STYLE, button, h, link, placePopover, slider, syncPin } from "./popover";
import { MARKERS_STYLE } from "./markers";
import {
  named,
  ADVANCED,
  ALL_PAUSE_KEYS,
  CAP_TEXT,
  CHANNELS,
  COMPRESS_KEYS,
  type CapKey,
  DETECTORS,
  FORMATS,
  LEVELS,
  LIMIT,
  LIMITS,
  PAUSE_LEVELS,
  PREPROCESS,
  type PauseNumberKey,
  type PreprocessKey,
  HUM_MODES,
  SHARE_TARGETS,
  SUPPRESSORS,
  clampCap,
  pauseNumber,
  pauseNumbersOf,
  pausePreset,
} from "./options";
import { RECORDING_STYLE, Voices } from "./recording";
import { REGION_BUTTONS } from "./region-buttons";
import { SELECTION_TOOLBAR_STYLE } from "./selection-toolbar";
import { boxOf, sizeNow } from "./size";
import { TOOLTIP_STYLE, Tooltips } from "./tooltip";
import {
  addStyle,
  type ChoiceKind,
  type FieldControls,
  type GraphState,
  type MenuHost,
  type MenuKind,
  type Menus,
  type MenusFactory,
  type QuickKind,
  type RegionOp,
  type TakeCommand,
  PAUSE_KEYS,
  QUICK_KEY,
  TITLES,
  formatLabel,
  isChoice,
  isEdit,
  levelLabel,
  needsEngine,
} from "./shared";
import { BUTTON_TITLES, HUM_TITLE, PAUSES_TITLE, SHARE_TITLE, addTitles, compressTitle, convertTitle, denoiseTitle, syncTitles } from "./titles";
import { keyText } from "../shared/keys";
import { t } from "../shared/t";

const TEXT = {
  sourceInfoLoading: t`Loading source info...`,
  playDescription: t`Playback and repeat options for this field.`,
  playAudio: t`Play audio`,
  playSelection: t`Play or pause the selected audio fragment`,
  playPart: t`Play selection`,
  pausePart: t`Pause selection`,
  busy: t`Wait for the current audio operation to finish.`,
  pace: t`Playback speed`,
  paceTitle: t`Plays the audio slower, at the same pitch. The file stays as it is.`,
  repeat: t`Repeat`,
  repeatTitle: t`Repeat selected region, or the whole graph when no region is selected.`,
  repeatPause: t`Pause between repeats`,
  autoAdvance: t`Auto-advance`,
  advanceAfter: t`Advance after`,
  noBack: t`Draw the graph before moving between markers.`,
  noForward: t`Choose a longer selected region before moving forward.`,
  saveDefaults: t`Promote these settings to default`,
  files: t`Audio files in this field`,
};
const SAVED_MS = 1400; // how long the save button shows that Python saved the defaults

const GRAPH_KEYS: readonly QuickKey[] = [...GRAPH_CHOICES.map((choice) => choice.key), DROPOUTS.key];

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
    description: t`Converts to a different format.`,
    video: VIDEOS.convert,
    options: FORMATS.map(([format, tooltip]) => [format, formatLabel(format), tooltip] as const),
    run: t`Run`,
  },
  share: {
    key: "share_target",
    description: t`Share this file online. The link will be copied to the clipboard.`,
    video: VIDEOS.share,
    options: SHARE_TARGETS,
    run: t`Upload and copy link`,
  },
  "reduce-size": {
    key: "size_reduction_mode",
    description: t`Compresses to MP3 by reducing bitrate, sample rate, or channels when that is safe.`,
    options: LEVELS.map(([mode, tooltip]) => [mode, levelLabel(mode), tooltip] as const),
    run: t`Run`,
  },
  denoise: {
    key: "denoise_algorithm",
    description: t`Removes noise and sometimes music from the audio. Different algorithms work better for different kinds of noise.`,
    video: VIDEOS.denoise,
    options: SUPPRESSORS,
    run: t`Run`,
  },
  "remove-pauses": {
    key: "pause_aggressiveness",
    description: t`Attempts to remove pauses between sentences.`,
    video: VIDEOS.pauses,
    options: PAUSE_LEVELS.map(([level, tooltip]) => [level, levelLabel(level), tooltip] as const),
    run: t`Run`,
  },
  "pitch-hum": {
    key: "pitch_hum_mode",
    description: t`Turns speech into a pitch-preserving hum by removing consonants and vowel differences. Useful for practicing intonation.`,
    video: VIDEOS.hum,
    options: HUM_MODES,
    run: t`Hum it now`,
  },
};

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
  speed: { label: t`Speed factor`, min: 1.01, max: 5, step: 0.01, decimals: 2, presets: [1.25, 1.5, 2, 3, 5], unit: ["x", ""], format: (value) => `x${value}` },
  volume: { label: t`Volume step (dB)`, min: 1, max: 40, step: 0.5, decimals: 2, presets: [3, 6, 15, 24, 40], unit: ["", "dB"], format: (value) => `${value} dB` },
  play: { label: TEXT.repeatPause, min: 0, max: 10, step: 0.1, decimals: 1, presets: [0, 0.5, 2, 10], unit: ["", "s"], format: (value) => `${value} s` },
  "record-voice": { label: t`Voice recording countdown (s)`, min: 0, max: 10, step: 1, decimals: 0, presets: [0, 3, 5], unit: ["", "s"], format: (value) => t`${value}s` },
};
const COUNTDOWN = "voice_recording_countdown_seconds";
const numberKey = (kind: QuickKind | "record-voice") => (kind === "record-voice" ? COUNTDOWN : QUICK_KEY[kind]);
const COMPARE = "compare_after_recording";
const STOPPABLE_MS = 800; // what ends sooner needs no Stop
const ADVANCE = "chorusing_auto_advance_by_default";
const AFTER = "chorusing_auto_advance_repeats";
const PACE = "playback_speed_percent";
interface QuickSpec {
  description: string;
  video: string;
  runs: ReadonlyArray<readonly [op: EditOp, text: string, name: string]>;
}
const QUICK: Readonly<Record<QuickKind, QuickSpec>> = {
  speed: {
    description: t`How much faster or slower to make the audio.`,
    video: VIDEOS.speed,
    runs: [
      ["slower", t`Make slower`, t`Slower`],
      ["faster", t`Make faster`, t`Faster`],
    ],
  },
  volume: {
    description: t`How much louder or quieter to make the audio.`,
    video: VIDEOS.volume,
    runs: [
      ["volume-down", t`Make quieter`, t`Volume -`],
      ["volume-up", t`Make louder`, t`Volume +`],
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
  toggle: HTMLElement;
  kind: MenuKind;
  node: HTMLElement;
  arrow: HTMLElement;
}

interface SourceInfo {
  filename: string;
  text: string | null; // null: Python has not answered yet
  error: boolean;
}

/** The menus that are lists of actions; the others are small windows. */
const LISTS: readonly MenuKind[] = ["file", "undo", "redo", "copy-file", "copy-selection", "copy-recording", "region"];
const pageConfig = (): Partial<MountData> => (window as { __snappyC?: Partial<MountData> }).__snappyC ?? {};

class SplitMenus implements Menus {
  readonly commands: Commands;
  private menu: OpenMenu | null = null;
  private saving: OpenMenu | null = null; // its save button was pressed; Python has not answered yet
  private readonly tooltips: Tooltips;
  // The Compress popover's line about each field's current file (F-TB-12); a new mount asks again.
  private info = new WeakMap<FieldControls, SourceInfo>();
  // Each shown graph area; a resize paints it again from its kept series (F-GRA-01).
  private graphs = new Map<FieldControls, FieldGraph>();
  private readonly voices: Voices;
  private patience = 0; // until a running command gets its Stop
  private stoppable = false; // it has it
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
    this.commands = new Commands(host);
    this.voices = new Voices(host, this.commands, (field) => this.graphs.get(field));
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
    document.addEventListener("contextmenu", (event) => this.onContextMenu(event));
    addStyle(STYLE);
    this.tooltips = new Tooltips((node, title) => this.describe(node, title));
  }

  // What a control's tooltip says beside its own title: Play names a selection it would play, and a disabled control
  // the reason (F-STA-02).
  private describe(node: HTMLElement, title: string): readonly [string, string] {
    const field = this.host.fieldFor(node);
    const command = node.dataset.saeCommand;
    if (node.closest(".sae-selection-toolbar") && command === "play") title = field?.state === "playing" ? TEXT.pausePart : TEXT.playPart;
    else if (command === "play" && field && this.host.partial(field)) title = TEXT.playSelection;
    const keys = pageConfig().keys?.[command ?? node.dataset.saeKey ?? ""] as string | undefined;
    if (keys) title += ` (${keyText(keys)})`;
    if (!(node as HTMLButtonElement).disabled) return [title, ""];
    const why = this.voices.reason(command);
    if (why) return [title, why];
    if (this.host.engine && needsEngine(node)) return [title, this.host.engine];
    if (field?.root.dataset.busy === "true") return [title, TEXT.busy];
    if (command === "chorusing-back") return [title, TEXT.noBack];
    if (command === "chorusing-forward") return [title, TEXT.noForward];
    return [title, command === "undo" ? t`Nothing to undo yet` : command === "redo" ? t`Nothing to redo yet` : ""];
  }

  titles = addTitles;

  syncTitles(field: FieldControls): void {
    syncTitles(this.host, field);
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

  // ``anchor``: what it opens at, if not the button that has it.
  open(field: FieldControls, kind: MenuKind, anchor?: HTMLElement): void {
    const toggle = anchor ?? field.root.querySelector<HTMLElement>(`[data-sae-menu="${kind}"]`);
    if (!toggle) return;
    this.tooltips.hide();
    const list = LISTS.includes(kind);
    const node = h("div", {
      class: list ? "sae-menu" : "sae-menu sae-popover",
      role: list ? "menu" : "dialog",
      "aria-label": kind === "file" ? TEXT.files : toggle.getAttribute("aria-label") ?? "",
      "data-kind": kind,
    });
    const arrow = h("span", { class: "sae-menu-arrow" });
    if (field.graph && this.graphs.get(field)?.node.contains(toggle)) field.root.append(node, arrow); // the plot has looks and gestures of its own
    else toggle.after(node, arrow);
    toggle.setAttribute("aria-expanded", "true");
    this.menu = { field, toggle, kind, node, arrow };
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
    const { toggle } = menu;
    toggle.setAttribute("aria-expanded", "false");
    if (refocus) toggle.focus();
    if (toggle.classList.contains("sae-menu-anchor")) toggle.remove();
  }

  click(event: Event, target: Element | null): boolean {
    const menu = this.menu;
    if (!menu) return false;
    if (target && menu.toggle.contains(target)) return false; // the runtime's toggle closes it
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
      this.syncTitles(field);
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
      this.commands.run(field, button.dataset.saeRun);
    } else if (button.dataset.saeRun === "preset") {
      host.runPreset(field);
    } else if (button.dataset.saeRun === "play") {
      this.close(true);
      host.playPause(field);
    } else if (button.dataset.saeTo !== undefined) {
      const to = Number(button.dataset.saeTo);
      const { kind } = menu;
      this.close(false);
      if (kind === "copy-selection") this.commands.cut(field, kind, to);
      else if (kind === "copy-recording") this.commands.copyFile(field, to, this.voices.file(field));
      else this.commands.copyFile(field, to);
    } else if (button.dataset.saeRegion !== undefined) {
      const wanted = button.dataset.saeRegion;
      if (wanted === "fields") {
        menu.kind = this.host.partial(field) ? "copy-selection" : "copy-file";
        this.fill(menu);
        this.place();
        menu.node.querySelector<HTMLElement>("[role^=menuitem]")?.focus();
      } else {
        this.close(false);
        if (wanted === "play") host.playPause(field);
        else this.commands.cut(field, wanted as RegionOp);
      }
    } else if (button.dataset.saeFile !== undefined) {
      this.close(true);
      host.pickFile(field, Number(button.dataset.saeFile));
    } else {
      const history = button.dataset.saeHistory;
      if (history === "undo" || history === "redo") {
        this.close(true);
        host.sendHistory(field, history, Number(button.dataset.saeSteps));
      }
    }
    return true;
  }

  refresh(): void {
    const menu = this.menu;
    if (menu && this.saving === menu) this.showSaved(menu);
    this.saving = null;
    if (menu?.kind === "play") this.syncPace(menu);
    if (menu && isNumberKind(menu.kind)) this.syncNumber(menu);
    else if (menu && isChoice(menu.kind)) this.syncChoice(menu);
    else if (menu?.kind === "graph") this.syncGraph(menu);
    for (const graph of this.graphs.values()) graph.syncSettings(this.host);
  }

  prepareGraph(field: FieldControls): void {
    this.voices.drop(field); // Redraw takes the recording away
    if (!this.graphs.has(field)) this.prepared = { field, graph: new FieldGraph(field, this.host, this.commands) };
  }

  graph(field: FieldControls): void {
    let graph = this.graphs.get(field);
    if (!graph) {
      graph = this.prepared?.field === field ? this.prepared.graph : new FieldGraph(field, this.host, this.commands);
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

  showSounds = showSounds;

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

  dropTake(field: FieldControls): void {
    this.voices.drop(field);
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

  private place(): void {
    if (this.menu) placePopover(this.menu.node, this.menu.arrow, this.menu.toggle);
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
        this.description(t`Choose how many seconds to count down before recording starts.`, VIDEOS.recordVoice),
        ...scale,
        this.compareSwitch(menu),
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
    } else if (kind === "copy-file" || kind === "copy-selection" || kind === "copy-recording") {
      this.fillFields(menu);
    } else if (kind === "region") {
      this.fillRegion(menu);
    } else {
      const steps = field.history[kind].map((label, index) =>
        button({ class: "sae-menu-item", role: "menuitem", "data-sae-history": kind, "data-sae-steps": String(index + 1) }, label),
      );
      menu.node.replaceChildren(...steps);
    }
  }

  key(command: ToolbarCommand | KeyCommand): void {
    if (command === "stop") {
      this.stopWork();
      return;
    }
    const active = document.activeElement;
    const fields = Array.from(document.querySelectorAll(".sae-controls"), (root) => this.host.fieldFor(root)).filter((field) => field?.filename);
    const field = fields.find((each) => each!.root.contains(active) || each!.root.previousElementSibling?.contains(active)) ?? fields[0];
    if (!field) return;
    if (command === "compare-recording" || command === "copy-recording" || command === "record-voice") {
      this.voices.key(field, command);
      return;
    }
    const shown = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${command}"]`);
    if (shown) {
      shown.click(); // nothing happens while it is disabled
      return;
    }
    // Its button is hidden: one for this press alone.
    const hidden = button({ "data-sae-command": command });
    const region = command in REGION_BUTTONS; // with a part selected these have a button in the graph
    if (region || (this.host.engine && needsEngine(hidden)) || ((command === "undo" || command === "redo") && !field.history[command].length)) return;
    if (command === "copy-file") {
      const anchor = h("span", { class: "sae-menu-anchor", tabindex: "-1" });
      this.close(false);
      field.root.prepend(anchor);
      if (!this.host.busy) this.open(field, command, anchor);
      return;
    }
    hidden.hidden = true;
    field.root.append(hidden);
    hidden.click();
    hidden.remove();
  }

  working(field: FieldControls, busy: boolean): void {
    if (!busy) {
      clearTimeout(this.patience);
      this.patience = 0;
      this.stoppable = false;
      this.commands.sharing = false;
    } else if (this.stoppable) {
      this.offerStop(field); // the status has a new text
    } else if (!this.patience) {
      this.patience = window.setTimeout(() => {
        this.patience = 0;
        this.stoppable = this.host.busy === field && !this.voices.active(field) && !this.commands.sharing;
        if (this.stoppable) this.offerStop(field);
      }, STOPPABLE_MS);
    }
  }

  // SPEC C32: beside the words that say what runs.
  private offerStop(field: FieldControls): void {
    const action = button({ "data-sae-key": "stop", "data-testid": `sae-stop-${field.ord}`, title: t`Stop this. The note stays as it is.` }, t`Stop`);
    action.addEventListener("click", () => this.stopWork());
    field.status.append(action);
  }

  private stopWork(): void {
    const field = this.host.busy;
    if (!field || this.commands.sharing) return;
    if (this.voices.active(field)) this.voices.press(field, "record-voice"); // Stop of the recording
    else this.host.send({ cmd: "stop", note: this.host.note, ord: field.ord });
  }

  // SPEC C34, under the countdown.
  private compareSwitch(menu: OpenMenu): HTMLElement {
    const input = h("input", { type: "checkbox", "data-sae-compare-after": "", "data-testid": `sae-split-${menu.field.ord}-record-voice-compare` });
    input.checked = this.host.quickValue(menu.field.ord, COMPARE);
    return h("label", { class: "sae-pop-check", title: t`Plays the speaker and then you as soon as you stop recording.` }, input, t`Compare after recording`);
  }

  // Where a copy can go (SPEC C18): the note's other fields; a recording's also this one (SPEC C33).
  private fillFields(menu: OpenMenu): void {
    const items = (pageConfig().names ?? []).flatMap((name, ord) =>
      ord === menu.field.ord && menu.kind !== "copy-recording" ? [] : [button({ class: "sae-menu-item", role: "menuitem", "data-sae-to": String(ord) }, name)],
    );
    const title = h("p", { class: "sae-pop-desc" }, items.length ? t`Copy into:` : t`This note has no other field.`);
    menu.node.replaceChildren(title, ...items);
  }

  // A right-click on the selected region: what its small toolbar does, in words (SPEC C18).
  private fillRegion(menu: OpenMenu): void {
    const { field } = menu;
    const cuts = this.host.partial(field) ? (["copy-selection", "fields", "delete-selection", "delete-rest"] as const) : (["fields"] as const);
    const items = (["play", ...cuts] as const).map((name) => {
      const [text, drawing] =
        name === "play"
          ? [field.state === "playing" ? TEXT.pausePart : TEXT.playPart, icon(field.state === "playing" ? "pause" : "play")]
          : name === "fields"
            ? [`${BUTTONS["copy-file"][0]}...`, icon("copy")]
            : [REGION_BUTTONS[name][0], REGION_BUTTONS[name][2]];
      const node = button({ class: "sae-menu-item sae-menu-drawn", role: "menuitem", "data-sae-region": name }, text);
      node.insertAdjacentHTML("afterbegin", drawing);
      return node;
    });
    menu.node.replaceChildren(...items);
  }

  // The selection's own menu instead of the browser's (SPEC C18).
  private onContextMenu(event: MouseEvent): void {
    const target = event.target instanceof Element ? event.target : null;
    const field = this.host.fieldFor(target);
    const graph = field && this.graphs.get(field);
    const plot = target?.closest(".sae-graph-plot");
    if (!field || !graph || !plot || this.host.busy || !graph.inSelection(event.clientX)) return;
    event.preventDefault();
    this.close(false);
    const anchor = h("span", { class: "sae-menu-anchor", tabindex: "-1" });
    const { left, top } = boxOf(plot);
    const size = sizeNow();
    anchor.style.left = `${event.clientX / size - left}px`;
    anchor.style.top = `${event.clientY / size - top}px`;
    plot.append(anchor);
    this.open(field, "region", anchor);
  }

  offerRemoval(field: FieldControls, copied: Copied): void {
    const action = button({ "data-testid": `sae-remove-copy-${field.ord}` }, t`Remove again`);
    action.addEventListener("click", () => {
      if (this.host.busy) return;
      this.host.lock(field);
      this.host.send({ cmd: "remove-copy", note: this.host.note, ord: field.ord, copied });
    });
    field.status.append(action);
  }

  // A popover's title row, with what belongs beside the title and the button that makes its values the defaults (F-SPL-04).
  private head(title: string, saveId: string, beside: HTMLElement | null = null): HTMLElement {
    const save = button({ class: "sae-pop-button sae-pop-save", "data-sae-save": "", "data-testid": saveId, title: TEXT.saveDefaults, "aria-label": TEXT.saveDefaults });
    save.innerHTML = icon("save");
    return h("div", { class: "sae-pop-head" }, h("strong", {}, title), beside, save);
  }

  private description(text: string, video?: string): HTMLElement {
    return h("p", { class: "sae-pop-desc" }, text, ...(video ? [" ", link(video, t`See video`)] : []));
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
    const runs = spec.runs.filter(([op]) => menu.field.root.querySelector(`[data-sae-command="${op}"]`));
    menu.node.replaceChildren(
      this.head(runs.length === 1 ? runs[0]![2] : TITLES[kind], `sae-split-${menu.field.ord}-${kind}-save-default`, field),
      this.description(spec.description, spec.video),
      ...scale,
      h("div", { class: "sae-pop-runs" }, ...runs.map(([op, text]) => this.run(menu, op, text, BUTTON_TITLES[op]))),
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
    const pace = h("input", { type: "range", min: "50", max: "100", step: "5", "aria-label": TEXT.pace, "data-sae-pace": "", "data-testid": `sae-split-${ord}-play-speed` });
    menu.node.replaceChildren(
      this.head(t`Play`, `sae-split-${ord}-play-save-default`),
      this.description(TEXT.playDescription, VIDEOS.play),
      h("div", { class: "sae-pop-head", title: TEXT.paceTitle }, h("label", {}, TEXT.pace)),
      slider(pace),
      h("label", { class: "sae-pop-check", title: `${TEXT.repeat}\n${TEXT.repeatTitle}` }, repeat, TEXT.repeat),
      h("div", { class: "sae-pop-head" }, h("label", {}, TEXT.repeatPause), field),
      ...scale,
      h("label", { class: "sae-pop-check" }, advance, TEXT.autoAdvance),
      h("div", { class: "sae-pop-head" }, h("label", {}, TEXT.advanceAfter), h("span", { class: "sae-pop-number" }, after, "x")),
      h("div", { class: "sae-pop-runs" }, this.run(menu, "play", TEXT.playAudio, BUTTON_TITLES.play)),
    );
    this.syncNumber(menu);
    this.syncAdvance(menu);
    this.syncPace(menu);
  }

  // Slower playback of the file as it is (SPEC C19).
  private syncPace(menu: OpenMenu): void {
    const input = menu.node.querySelector<HTMLInputElement>("[data-sae-pace]");
    if (!input) return;
    const value = this.host.quickValue(menu.field.ord, PACE);
    input.value = String(value);
    syncPin(input, `${value} %`);
  }

  private setPace(menu: OpenMenu, percent: number): void {
    const { audio, ord } = menu.field;
    this.host.setLocal(ord, PACE, percent);
    if (audio) audio.playbackRate = percent / 100;
    this.syncPace(menu);
  }

  // Auto-advance needs Repeat, and its number auto-advance: without Repeat the field keeps its choice, shown off (F-CHO-04).
  private syncAdvance(menu: OpenMenu, typing = false): void {
    const { ord, repeat } = menu.field;
    const advance = menu.node.querySelector<HTMLInputElement>("[data-sae-advance]")!;
    const after = menu.node.querySelector<HTMLInputElement>("[data-sae-after]")!;
    advance.disabled = !repeat;
    advance.checked = repeat && this.host.quickValue(ord, ADVANCE);
    after.disabled = !advance.checked;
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
      button({ class: "sae-pop-button", role: "radio", "aria-checked": "false", [data]: value, "data-testid": testid, title }, named(value, text)),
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
      this.syncTitles(field);
    });
    menu.node.replaceChildren(
      h("div", { class: "sae-pop-head" }, h("strong", {}, t`Preset`)),
      h("label", { class: "sae-pop-preset" }, t`Preset`, select),
      h("div", { class: "sae-pop-runs" }, this.run(menu, "preset", t`Preset`)),
    );
  }

  private limits(menu: OpenMenu): HTMLElement {
    const title = t`Cleaning strength`;
    const id = `sae-split-${menu.field.ord}-denoise-dpdfnet-aggressiveness`;
    const options = LIMITS.map(([limit, level, tooltip]) => [String(limit), levelLabel(level), tooltip, `${id}-${limit}`] as const);
    const row = this.options(title, "data-sae-limit", options);
    row.dataset.testid = id;
    return h("section", { class: "sae-pop-group sae-pop-field sae-pop-extra" }, h("h4", {}, title), row);
  }

  private detectors(menu: OpenMenu): HTMLElement {
    const title = t`Pause detection`;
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
      this.head(t`Graph`, "sae-graph-save-default"),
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
    const channels = select(CHANNELS);
    const info = h("p", { class: "sae-pop-desc sae-source-info" });
    info.hidden = true;
    const details = h(
      "details",
      { class: "sae-advanced", "data-testid": id("advanced-params") },
      h("summary", {}, ADVANCED),
      info,
      h(
        "div",
        { class: "sae-caps" },
        cap("size_reduction_bitrate_kbps", "bitrate-kbps", ...CAP_TEXT.size_reduction_bitrate_kbps, bitrate),
        cap("size_reduction_sample_rate_hz", "sample-rate-hz", ...CAP_TEXT.size_reduction_sample_rate_hz, rates),
        cap("size_reduction_channels", "channels", ...CAP_TEXT.size_reduction_channels, channels),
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
    const numbers = pauseNumbersOf(detector).map(({ slug, label, help, range, step }, index) => {
      const key = keys[index] as PauseNumberKey;
      const input = h("input", { type: "number", min: String(range[0]), max: String(range[1]), step: String(step) });
      return h("label", { class: "sae-cap" }, this.capLabel(key, id(slug), label, help, input), input);
    });
    const box = h("input", { type: "checkbox" });
    const cleaned = h("label", { class: "sae-cap sae-cap-check" }, box, this.capLabel(keys[3], id("preprocess-denoise"), ...PREPROCESS, box));
    const details = h(
      "details",
      { class: "sae-advanced", "data-testid": id("advanced-params") },
      h("summary", {}, ADVANCED),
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
      return { repeat_playback_by_default: field.repeat, repeat_pause_seconds: field.pause, [ADVANCE]: advance, [AFTER]: this.host.quickValue(field.ord, AFTER), [PACE]: this.host.quickValue(field.ord, PACE) };
    }
    const keys: readonly QuickKey[] =
      kind === "reduce-size" ? COMPRESS_KEYS : kind === "graph" ? GRAPH_KEYS : kind === "denoise" ? ["denoise_algorithm", LIMIT] : kind === "record-voice" ? [COUNTDOWN, COMPARE] : kind === "remove-pauses" ? ["pause_aggressiveness", "pause_detection_algorithm", ...PAUSE_KEYS[this.host.quickValue(field.ord, "pause_detection_algorithm")]] : [isChoice(kind) ? CHOICES[kind].key : numberKey(kind as QuickKind)];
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
    if (input?.dataset.saePace !== undefined && menu?.node.contains(input)) {
      this.setPace(menu, Number(input.value));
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
      if (!menu.field.repeat) this.host.endWait(menu.field);
      this.syncAdvance(menu);
    } else if (control.dataset.saeAdvance !== undefined) {
      this.host.setLocal(menu.field.ord, ADVANCE, (control as HTMLInputElement).checked);
      this.syncAdvance(menu);
    } else if (control.dataset.saeCompareAfter !== undefined) {
      this.host.setLocal(menu.field.ord, COMPARE, (control as HTMLInputElement).checked);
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
    if (event.key === "Tab") {
      // The focus stays in the menu (SPEC §5.3): from its last control on to the first, and back.
      const all = Array.from(menu.node.querySelectorAll<HTMLElement>("button,a[href],input,select,summary")).filter((node) =>
        node.matches(":not(:disabled)") && node.tabIndex >= 0 && node.checkVisibility({ visibilityProperty: true }),
      );
      const at = all.indexOf(document.activeElement as HTMLElement);
      const edge = event.shiftKey ? 0 : all.length - 1;
      if (at < 0 || at === edge) {
        event.preventDefault();
        all[event.shiftKey ? all.length - 1 : 0]?.focus();
      }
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
