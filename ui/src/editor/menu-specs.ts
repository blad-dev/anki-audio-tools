// What the split buttons' menus are made of: their choices, numbers, texts and styles.
import type {
  EditOp,
  MountData,
  QuickKey,
} from "../shared/contracts";
import { DROPOUTS, GRAPH_CHOICES, GRAPH_STYLE } from "./graph-options";
import { HELP_STYLE } from "./help";
import { VIDEOS } from "./links";
import { POPOVER_STYLE } from "./popover";
import { MARKERS_STYLE } from "./markers";
import {
  FORMATS,
  LEVELS,
  PAUSE_LEVELS,
  HUM_MODES,
  SHARE_TARGETS,
  SUPPRESSORS,
} from "./options";
import { RECORDING_STYLE } from "./recording";
import { SELECTION_TOOLBAR_STYLE } from "./selection-toolbar";
import { TOOLTIP_STYLE } from "./tooltip";
import {
  type ChoiceKind,
  type FieldControls,
  type MenuKind,
  type QuickKind,
  QUICK_KEY,
  formatLabel,
  levelLabel,
} from "./shared";
import { t } from "../shared/t";

export const TEXT = {
  sourceInfoLoading: t`Loading source info...`,
  playDescription: t`Playback and repeat options for this field.`,
  playAudio: t`Play audio`,
  playSelection: t`Play or pause the selected audio fragment`,
  playPart: t`Play selection`,
  pausePart: t`Pause selection`,
  busy: t`Wait for the current audio operation to finish.`,
  pace: t`Playback speed`,
  paceTitle: t`Plays the audio slower or faster, at the same pitch. The file stays as it is.`,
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
export const SAVED_MS = 1400; // how long the save button shows that Python saved the defaults

export const GRAPH_KEYS: readonly QuickKey[] = [...GRAPH_CHOICES.map((choice) => choice.key), DROPOUTS.key];

// The popovers that pick one value from a list (F-TB-09, F-TB-11): the original's texts. A run button
// does what the split's primary button does.
export interface ChoiceSpec {
  key: "output_format" | "share_target" | "size_reduction_mode" | "denoise_algorithm" | "pause_aggressiveness" | "pitch_hum_mode";
  description: string;
  video?: string;
  options: ReadonlyArray<readonly [string, string, string]>; // value, label, tooltip
  run: string;
}
export const CHOICES: Readonly<Record<ChoiceKind, ChoiceSpec>> = {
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
export type NumberKind = QuickKind | "play" | "record-voice";
export interface NumberSpec {
  label: string;
  min: number;
  max: number;
  step: number;
  decimals: number;
  presets: readonly number[];
  unit: readonly [string, string]; // before and after the number field
  format: (value: number) => string;
}
export const NUMBERS: Readonly<Record<NumberKind, NumberSpec>> = {
  speed: { label: t`Speed factor`, min: 1.01, max: 5, step: 0.01, decimals: 2, presets: [1.25, 1.5, 2, 3, 5], unit: ["x", ""], format: (value) => `x${value}` },
  volume: { label: t`Volume step (dB)`, min: 1, max: 40, step: 0.5, decimals: 2, presets: [3, 6, 15, 24, 40], unit: ["", "dB"], format: (value) => `${value} dB` },
  play: { label: TEXT.repeatPause, min: 0, max: 10, step: 0.1, decimals: 1, presets: [0, 0.5, 2, 10], unit: ["", "s"], format: (value) => `${value} s` },
  "record-voice": { label: t`Voice recording countdown (s)`, min: 0, max: 10, step: 1, decimals: 0, presets: [0, 3, 5], unit: ["", "s"], format: (value) => t`${value}s` },
};
export const COUNTDOWN = "voice_recording_countdown_seconds";
export const numberKey = (kind: QuickKind | "record-voice") => (kind === "record-voice" ? COUNTDOWN : QUICK_KEY[kind]);
export const COMPARE = "compare_after_recording";
export const STOPPABLE_MS = 800; // what ends sooner needs no Stop
export const ADVANCE = "chorusing_auto_advance_by_default";
export const AFTER = "chorusing_auto_advance_repeats";
export const PACE = "playback_speed_percent";
// The slider's stops: close together where one listens, far apart towards what Chromium can just play. 100 is the middle.
export const PACES = [7, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 125, 130, 140, 150, 175, 200, 250, 300, 400, 500, 600, 800, 1000, 1200, 1600];
export interface QuickSpec {
  description: string;
  video: string;
  runs: ReadonlyArray<readonly [op: EditOp, text: string, name: string]>;
}
export const QUICK: Readonly<Record<QuickKind, QuickSpec>> = {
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

export function clampNumber(spec: NumberSpec, value: number): number {
  return Math.min(spec.max, Math.max(spec.min, Number(value.toFixed(spec.decimals))));
}

export function isNumberKind(kind: MenuKind): kind is NumberKind {
  return kind === "speed" || kind === "volume" || kind === "play" || kind === "record-voice";
}

export const STYLE = POPOVER_STYLE + HELP_STYLE + TOOLTIP_STYLE + GRAPH_STYLE + SELECTION_TOOLBAR_STYLE + MARKERS_STYLE + RECORDING_STYLE;

export interface OpenMenu {
  field: FieldControls;
  toggle: HTMLElement;
  kind: MenuKind;
  node: HTMLElement;
  arrow: HTMLElement;
}

export interface SourceInfo {
  filename: string;
  text: string | null; // null: Python has not answered yet
  error: boolean;
}

/** The menus that are lists of actions; the others are small windows. */
export const LISTS: readonly MenuKind[] = ["file", "undo", "redo", "copy-file", "copy-selection", "copy-recording", "region"];
export const pageConfig = (): Partial<MountData> => (window as { __snappyC?: Partial<MountData> }).__snappyC ?? {};

