// The quick settings Python sends with the first note, as config.json has them.
import type { QuickSettings } from "../src/shared/contracts";

export const DEFAULT_QUICK: QuickSettings = {
  speed_step: 1.5,
  volume_step_db: 15,
  output_format: "source",
  share_target: "litterbox",
  size_reduction_mode: "normal",
  size_reduction_bitrate_kbps: 64,
  size_reduction_sample_rate_hz: 32000,
  size_reduction_channels: 1,
  denoise_algorithm: "standard",
  dpdfnet_attn_limit_db: 12,
  pause_aggressiveness: "normal",
  pause_detection_algorithm: "silencedetect",
  pause_silencedetect_threshold_db: -45,
  pause_silencedetect_min_silence_seconds: 0.3,
  pause_silencedetect_min_speech_seconds: 0.1,
  pause_silencedetect_preprocess_denoise: true,
  pause_silero_threshold: 0.5,
  pause_silero_min_silence_seconds: 0.45,
  pause_silero_min_speech_seconds: 0.1,
  pause_silero_preprocess_denoise: false,
  pitch_hum_mode: "direct",
  chorusing_auto_advance_by_default: false,
  chorusing_auto_advance_repeats: 3,
  playback_speed_percent: 100,
  voice_recording_countdown_seconds: 0,
  compare_after_recording: false,
  graph_voice_range: "general",
  graph_recording_condition: "auto",
  graph_smoothness: "very_smooth",
  graph_voice_lock: "balanced",
  graph_connect_short_dropouts_ms: 240,
};

/** The page's runtime as Python's first note leaves it. */
export function withDefaults<T>(runtime: T): T {
  (runtime as { quick: QuickSettings }).quick = DEFAULT_QUICK;
  return runtime;
}

/** What the page sent, without the name it adds to every command with a file (its own test is in core.test.ts). */
export function unnamed(message: string): string {
  return "snappy:" + JSON.stringify({ ...JSON.parse(message.slice("snappy:".length)), name: undefined });
}
