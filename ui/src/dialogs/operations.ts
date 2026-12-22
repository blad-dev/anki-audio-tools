// The operations Batch, a preset's steps and trigger rules can run, and what each of them is run with.
import type { BatchOperation, QuickSettings } from "../shared/contracts";
import { LIMIT } from "../editor/options";
import { PAUSE_KEYS } from "../editor/shared";

export type Parameters = Record<string, unknown>;

export const OPERATIONS: ReadonlyArray<readonly [BatchOperation, string]> = [
  ["graph", "Graph"],
  ["convert", "Convert"],
  ["reduce_size", "Compress Audio"],
  ["denoise", "Denoise"],
  ["remove_pauses", "Shorten Pauses"],
  ["slower", "Slower"],
  ["faster", "Faster"],
  ["volume_down", "Volume -"],
  ["volume_up", "Volume +"],
  ["preset", "Preset"],
];
export const operationLabel = (operation: BatchOperation): string => OPERATIONS.find(([value]) => value === operation)![1];

export const SPEED: Partial<Record<BatchOperation, string>> = {
  slower: "How many times slower should the audio become?",
  faster: "How many times faster should the audio become?",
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
