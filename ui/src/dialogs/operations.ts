// The operations Batch, a preset's steps and trigger rules can run, and what each of them is run with.
import type { BatchOperation, QuickSettings } from "../shared/contracts";
import { LIMIT } from "../editor/options";
import { PAUSE_KEYS } from "../editor/shared";
import { t } from "../shared/t";

export type Parameters = Record<string, unknown>;

export const OPERATIONS: ReadonlyArray<readonly [BatchOperation, string]> = [
  ["graph", t`Graph`],
  ["convert", t`Convert`],
  ["reduce_size", t`Compress Audio`],
  ["denoise", t`Denoise`],
  ["remove_pauses", t`Shorten Pauses`],
  ["slower", t`Slower`],
  ["faster", t`Faster`],
  ["volume_down", t`Volume -`],
  ["volume_up", t`Volume +`],
  ["loudness", t`Same Loudness`],
  ["preset", t`Preset`],
];
export const operationLabel = (operation: BatchOperation): string => OPERATIONS.find(([value]) => value === operation)![1];

export const SPEED: Partial<Record<BatchOperation, string>> = {
  slower: t`How many times slower should the audio become?`,
  faster: t`How many times faster should the audio become?`,
};

/** What ``quick`` says for the operation, by the names of a preset's step. */
export function stepParameters(operation: BatchOperation | null, quick: QuickSettings): Parameters {
  switch (operation) {
    case "slower":
    case "faster":
      return { speed_step: quick.speed_step };
    case "volume_down":
    case "volume_up":
      return { volume_step_db: quick.volume_step_db };
    case "convert":
      return { target_format: quick.output_format };
    case "denoise":
      return { denoise_algorithm: quick.denoise_algorithm, [LIMIT]: quick[LIMIT] };
    case "reduce_size":
      return {
        size_reduction_mode: quick.size_reduction_mode,
        size_reduction_bitrate_kbps: quick.size_reduction_bitrate_kbps,
        size_reduction_sample_rate_hz: quick.size_reduction_sample_rate_hz,
        size_reduction_channels: quick.size_reduction_channels,
      };
    case "remove_pauses": {
      const [threshold, silence, speech, cleaned] = PAUSE_KEYS[quick.pause_detection_algorithm];
      return {
        pause_aggressiveness: quick.pause_aggressiveness,
        pause_detection_algorithm: quick.pause_detection_algorithm,
        pause_threshold: quick[threshold],
        pause_min_silence_seconds: quick[silence],
        pause_min_speech_seconds: quick[speech],
        pause_preprocess_denoise: quick[cleaned],
      };
    }
    default:
      return {};
  }
}
