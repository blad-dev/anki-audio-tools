// The settings that the editor's popovers and the dialogs offer: their values, the original's texts, and their ranges.
import type {
  PauseDetector,
  PauseAggressiveness,
  DenoiseAlgorithm,
  SizeReductionMode,
  ConvertFormat,
  PitchHumMode,
  QuickSettings,
  ShareTarget,
} from "../shared/contracts";
import {
  PAUSE_AGGRESSIVENESS_LEVELS,
  SIZE_REDUCTION_BITRATE_KBPS_RANGE,
  SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES,
  SIZE_REDUCTION_CHANNELS_RANGE,
  PAUSE_THRESHOLD_DB_RANGE,
  PAUSE_THRESHOLD_RANGE,
  PAUSE_SECONDS_RANGE,
} from "../shared/contracts";
import { h } from "./popover";
import { PAUSE_KEYS, DENOISE_NAMES } from "./shared";
import { t } from "../shared/t";

// The Convert popover's formats (F-TB-11): the original's labels and descriptions; "source" is the Settings-only
// "Same as source", which converts nothing.
export const FORMATS: ReadonlyArray<readonly [ConvertFormat, string]> = [
  ["mp3", t`Most portable. Guaranteed to work in AnkiMobile and broadly supported everywhere.`],
  ["m4a", t`Small modern file with good quality, especially on Apple devices.`],
  ["wav", t`Uncompressed and large. Best for temporary editing, not daily review media.`],
  ["flac", t`Lossless and smaller than WAV. Good for archiving, but less portable than MP3.`],
];

// Compress Audio (F-TB-12, F-OPS-18): the levels with the original's tooltips, and each level's own caps.
export const LEVELS: ReadonlyArray<readonly [SizeReductionMode, string]> = [
  ["gentle", t`Keeps stereo and normal sample rates when possible.\nBest when you only need modest savings.`],
  ["normal", t`Good default for phone review clips.\nUses lower bitrate and mono when safe.`],
  ["aggressive", t`Smallest files with more audible quality loss.\nUseful for throwaway or very space-constrained decks.`],
];
export const CAPS = ["size_reduction_bitrate_kbps", "size_reduction_sample_rate_hz", "size_reduction_channels"] as const;
export type CapKey = (typeof CAPS)[number];
export const COMPRESS_KEYS = ["size_reduction_mode", ...CAPS] as const;

// Shorten Pauses (F-TB-13, F-OPS-10): the levels with the original's descriptions, and the numbers each one starts from.
export const PAUSE_LEVELS: ReadonlyArray<readonly [PauseAggressiveness, string]> = [
  ["gentle", t`Removes only longer silences, usually above about 700 ms. Lowest risk of clipping natural rhythm.`],
  ["normal", t`Shortens common sentence gaps, usually above about 450 ms. Good default for review clips.`],
  ["aggressive", t`Cuts shorter pauses too, often above about 150 ms. Can make speech feel rushed.`],
];
export const DETECTORS: ReadonlyArray<readonly [PauseDetector, string, string]> = [
  ["silencedetect", t`By volume`, t`Uses ffmpeg silence detection with optional denoise preprocessing.\nGood default for noisy cards.`],
  ["silero_vad", t`By voice`, t`Uses a speech detector trained to separate voice from silence.\nOften faster and better for normal speech clips.`],
];
export type PauseNumberKey = (typeof PAUSE_KEYS)[PauseDetector][0 | 1 | 2];
export type PreprocessKey = (typeof PAUSE_KEYS)[PauseDetector][3];
export interface PauseNumber {
  slug: string;
  label: string;
  help: string;
  range: readonly [number, number];
  step: number;
  unit: string;
}
export const THRESHOLDS: Readonly<Record<PauseDetector, PauseNumber>> = {
  silencedetect: {
    slug: "threshold",
    label: t`Threshold (dB)`,
    help: t`How quiet audio must be before ffmpeg treats it as silence. Use a less negative value, for example -35 dB, when background music or room noise should not be cut as a pause.`,
    range: PAUSE_THRESHOLD_DB_RANGE,
    step: 0.5,
    unit: "dB",
  },
  silero_vad: {
    slug: "threshold",
    label: t`Threshold (probability)`,
    help: t`How confident Silero must be that a frame is speech. Raise it, for example from 0.50 to 0.80, when background music or noise is being mistaken for speech.`,
    range: PAUSE_THRESHOLD_RANGE,
    step: 0.01,
    unit: "",
  },
};
export const PAUSE_LENGTHS: readonly PauseNumber[] = [
  {
    slug: "min-silence-seconds",
    label: t`Min silence (s)`,
    help: t`The shortest detected pause that can be removed. Increase it to keep small natural gaps; decrease it to cut quick hesitations.`,
    range: PAUSE_SECONDS_RANGE,
    step: 0.01,
    unit: "s",
  },
  {
    slug: "min-speech-seconds",
    label: t`Min speech (s)`,
    help: t`The shortest speech or sound island that protects a gap from being merged into one pause. Increase it to preserve short words or breaths between pauses.`,
    range: PAUSE_SECONDS_RANGE,
    step: 0.01,
    unit: "s",
  },
];
export const pauseNumbersOf = (detector: PauseDetector): readonly PauseNumber[] => [THRESHOLDS[detector], ...PAUSE_LENGTHS];
export const ALL_PAUSE_KEYS = ["pause_aggressiveness", "pause_detection_algorithm", ...PAUSE_KEYS.silencedetect, ...PAUSE_KEYS.silero_vad] as const;

// What a level sets for a detector: its numbers, and silencedetect hears a cleaned clip.
export function pausePreset(detector: PauseDetector, choice: PauseAggressiveness): readonly [number, number, number, boolean] {
  const level = PAUSE_AGGRESSIVENESS_LEVELS[choice];
  return detector === "silero_vad"
    ? [level.silero_threshold, level.silero_min_silence_seconds, level.silero_min_speech_seconds, false]
    : [level.silencedetect_threshold_db, level.silencedetect_min_silence_seconds, level.silencedetect_min_speech_seconds, true];
}

export function pauseNumber({ range, unit }: PauseNumber, raw: number): number {
  const value = Math.min(range[1], Math.max(range[0], raw));
  return unit === "s" ? Number(value.toFixed(3)) : value;
}
// A cap brought into its setting (F-OPS-18): 16–320 kbps, the nearest MP3 sample rate, 1–2 channels.
export function clampCap(key: CapKey, raw: number): number {
  const value = Math.round(raw);
  if (key === "size_reduction_sample_rate_hz") {
    return SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.reduce((best, rate) => (Math.abs(rate - value) < Math.abs(best - value) ? rate : best));
  }
  const [low, high] = key === "size_reduction_bitrate_kbps" ? SIZE_REDUCTION_BITRATE_KBPS_RANGE : SIZE_REDUCTION_CHANNELS_RANGE;
  return Math.min(high, Math.max(low, value));
}

// DPDFNet's aggressiveness (F-TB-14, F-OPS-14).
export const LIMIT = "dpdfnet_attn_limit_db";
export const LIMITS: ReadonlyArray<readonly [QuickSettings[typeof LIMIT], SizeReductionMode, string]> = [
  [6, "gentle", t`Light cleanup.\nUse when the recording is already clear and you want fewer artifacts.`],
  [12, "normal", t`Balanced cleanup.\nGood default when noise is present but the voice is still clear.`],
  [18, "aggressive", t`Strong cleanup.\nUse when noise is distracting, but expect a higher chance of metallic artifacts.`],
];

// What stands in small print under a plain name: the method, by the name it has elsewhere.
export const METHODS: Readonly<Record<string, string>> = { standard: "DeepFilterNet", rnnoise: "RNNoise", dpdfnet: "DPDFNet", voice_only: "Spleeter", silencedetect: "FFmpeg", silero_vad: "Silero VAD" };

/** A choice's name, with its method in small print if it has one. */
export function named(value: string | number, name: string): string | HTMLElement {
  const method = METHODS[value];
  return method ? h("span", { class: "sae-named" }, name, " ", h("small", {}, method)) : name;
}

// The suppressors: value, name, tooltip (F-TB-14).
export const SUPPRESSORS: ReadonlyArray<readonly [DenoiseAlgorithm, string, string]> = [
  ["standard", DENOISE_NAMES.standard, t`General cleanup for everyday background noise.\nStart here for most recordings.`],
  ["rnnoise", DENOISE_NAMES.rnnoise, t`Light, fast speech denoise.\nUse it for hiss, fan noise, or low-power machines.`],
  ["dpdfnet", DENOISE_NAMES.dpdfnet, t`Stronger modern denoise with an aggressiveness control.\nUse it when Standard leaves too much noise.`],
  ["voice_only", DENOISE_NAMES.voice_only, t`Separates the vocals stem from accompaniment with Sherpa Spleeter.\nBest for mixed music or backing tracks, and less reliable for spoken-word isolation.`],
];

// The caps' names and help (F-TB-12).
export const CAP_TEXT: Readonly<Record<CapKey, readonly [string, string]>> = {
  size_reduction_bitrate_kbps: [t`Bitrate cap (kbps)`, t`Sets the MP3 bitrate cap passed as -b:a. The renderer still avoids increasing known source bitrate.`],
  size_reduction_sample_rate_hz: [t`Sample rate cap (Hz)`, t`Sets the sample-rate cap passed as -ar. The renderer omits upsampling when the source is already lower.`],
  size_reduction_channels: [t`Channel cap`, t`Sets the channel cap passed as -ac. Mono saves the most space; stereo preserves left/right separation.`],
};
export const CHANNELS: ReadonlyArray<readonly [number, string]> = [[1, t`Mono`], [2, t`Stereo`]];
export const PREPROCESS = [t`Preprocess with denoise`, t`Runs denoise before detection only. Pause cuts are still rendered from the original audio, so this helps analysis without changing the kept sound.`] as const;
export const ADVANCED = t`Advanced Params`;

// Where Share uploads to (F-TB-08), and Pitch Hum's modes (F-TB-15).
export const SHARE_TARGETS: ReadonlyArray<readonly [ShareTarget, string, string]> = [
  ["catbox", t`Catbox`, t`Permanent public upload while the Catbox service keeps it available.\nUse this when you want a link that should last.`],
  ["litterbox", t`Litterbox (3 days)`, t`Temporary public upload that expires after about 3 days.\nUse this for quick sharing when the link does not need to last.`],
];
export const HUM_MODES: ReadonlyArray<readonly [PitchHumMode, string, string]> = [
  ["direct", t`Pitch-to-hum`, t`Fast mode that follows detected pitch directly.`],
  ["pitch_tier", t`PitchTier`, t`Uses Praat PitchTier resynthesis when available. More controlled, but slower.`],
];
