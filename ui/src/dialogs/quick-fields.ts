// The fields of Denoise, Compress Audio and Shorten Pauses, which Batch, the Settings window and its presets share.
// They write into the ``quick`` they are given.
import type { PauseAggressiveness, QuickSettings, SizeReductionMode } from "../shared/contracts";
import { SIZE_REDUCTION_BITRATE_KBPS_RANGE, SIZE_REDUCTION_LEVELS, SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES } from "../shared/contracts";
import { ADVANCED, CAP_TEXT, CHANNELS, DETECTORS, LEVELS, LIMIT, LIMITS, PAUSE_LEVELS, PREPROCESS, SUPPRESSORS, clampCap, pauseNumber, pauseNumbersOf, pausePreset } from "../editor/options";
import { h } from "../editor/popover";
import { PAUSE_KEYS, levelLabel } from "../editor/shared";
import { advanced, advancedCheck, choices, number, select, type Option } from "./form";
import { t } from "../shared/t";

/** What the test ids start with: the choices', and the advanced settings'. */
export interface Ids {
  choice: string;
  advanced: string;
}

export function denoiseFields(quick: QuickSettings, ids: Ids, name: string, chosen?: () => void): { algorithm: HTMLElement; limit: HTMLElement } {
  const limits = LIMITS.map(([value, level, tip]) => [value, levelLabel(level), tip] as const);
  return {
    algorithm: choices(name, `${ids.choice}denoise-algorithm`, SUPPRESSORS, quick.denoise_algorithm, (value) => {
      quick.denoise_algorithm = value;
      chosen?.();
    }),
    limit: choices(t`DPDFNet Aggressiveness`, `${ids.choice}dpdfnet-attn-limit-db`, limits, quick[LIMIT], (value) => (quick[LIMIT] = value)),
  };
}

export function compressFields(quick: QuickSettings, ids: Ids, plain = false): { level: HTMLElement; details: HTMLDetailsElement } {
  const id = `${ids.advanced}size-reduction`;
  const caps = (): HTMLElement => {
    const [low, high] = SIZE_REDUCTION_BITRATE_KBPS_RANGE;
    const choice = (key: "size_reduction_sample_rate_hz" | "size_reduction_channels", testId: string, options: readonly Option[]) => {
      const [name, help] = CAP_TEXT[key];
      const node = select(name, testId, options, String(quick[key]));
      node.addEventListener("change", () => Object.assign(quick, { [key]: Number(node.value) }));
      return advanced(name, help, node, testId);
    };
    const bitrate = number(quick.size_reduction_bitrate_kbps, { range: [low, high], step: 1, unit: "kbps", testId: `${id}-bitrate-kbps` }, (value) => {
      quick.size_reduction_bitrate_kbps = clampCap("size_reduction_bitrate_kbps", value);
    });
    return h(
      "div",
      {},
      advanced(...CAP_TEXT.size_reduction_bitrate_kbps, bitrate, `${id}-bitrate-kbps`),
      choice("size_reduction_sample_rate_hz", `${id}-sample-rate-hz`, SIZE_REDUCTION_SAMPLE_RATE_HZ_VALUES.map((rate) => [String(rate), `${rate} Hz`] as const)),
      choice("size_reduction_channels", `${id}-channels`, CHANNELS.map(([value, text]) => [String(value), text] as const)),
    );
  };
  const details = h("details", { class: "sae-advanced", "data-testid": `${id}-advanced-params` }, h("summary", {}, ADVANCED), caps());
  const levels = LEVELS.map(([mode, tip]) => [mode, levelLabel(mode), tip] as const);
  const choose = (mode: SizeReductionMode): void => {
    const { bitrate_kbps, sample_rate_hz, channels } = SIZE_REDUCTION_LEVELS[mode];
    Object.assign(quick, { size_reduction_mode: mode, size_reduction_bitrate_kbps: bitrate_kbps, size_reduction_sample_rate_hz: sample_rate_hz, size_reduction_channels: channels });
    details.lastElementChild!.replaceWith(caps());
  };
  return { level: choices(t`Default compression level`, `${ids.choice}size-reduction-mode`, levels, quick.size_reduction_mode, choose, plain), details };
}

export function pauseFields(quick: QuickSettings, ids: Ids): { level: HTMLElement; detector: HTMLElement; details: HTMLDetailsElement } {
  const id = `${ids.advanced}pause`;
  const numbers = (): HTMLElement => {
    const detector = quick.pause_detection_algorithm;
    const keys = PAUSE_KEYS[detector];
    const inputs = pauseNumbersOf(detector).map((spec, index) => {
      const key = keys[index] as (typeof keys)[0 | 1 | 2];
      const testId = `${id}-${spec.slug}`;
      const input = number(quick[key], { range: spec.range, step: spec.step, unit: spec.unit, testId }, (value) => (quick[key] = pauseNumber(spec, value)));
      return advanced(spec.label, spec.help, input, testId);
    });
    return h("div", {}, ...inputs, advancedCheck(...PREPROCESS, quick[keys[3]], `${id}-preprocess-denoise`, (value) => (quick[keys[3]] = value)));
  };
  const details = h("details", { class: "sae-advanced", "data-testid": `${id}-advanced-params` }, h("summary", {}, ADVANCED), numbers());
  const levels = PAUSE_LEVELS.map(([level, tip]) => [level, levelLabel(level), tip] as const);
  const choose = (level: PauseAggressiveness): void => {
    const detector = quick.pause_detection_algorithm;
    const values = pausePreset(detector, level);
    quick.pause_aggressiveness = level;
    PAUSE_KEYS[detector].forEach((key, index) => Object.assign(quick, { [key]: values[index] }));
    details.lastElementChild!.replaceWith(numbers());
  };
  return {
    level: choices(t`Shorten pauses level`, `${ids.choice}pause-aggressiveness`, levels, quick.pause_aggressiveness, choose),
    detector: choices(t`Pause detection`, `${ids.choice}pause-detection-algorithm`, DETECTORS, quick.pause_detection_algorithm, (detector) => {
      quick.pause_detection_algorithm = detector;
      details.open = false;
      details.lastElementChild!.replaceWith(numbers());
    }),
    details,
  };
}
