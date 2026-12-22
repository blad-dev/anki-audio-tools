// "Run Audio Batch Operation": the operation, the fields and this run's settings (F-BAT-01..03).
import type { BatchOperation, BatchPreset, BatchView, DialogCommand, QuickSettings } from "../shared/contracts";
import { FORMATS, LIMIT } from "../editor/options";
import { h } from "../editor/popover";
import { PAUSE_KEYS, formatLabel } from "../editor/shared";
import { field, number, select, type Option } from "./form";
import { compressFields, denoiseFields, pauseFields } from "./quick-fields";
import type { RunForm, RunTexts } from "./run";

const IDS = { choice: "batch-", advanced: "batch-" };
const OPERATIONS: ReadonlyArray<readonly [BatchOperation, string]> = [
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
const SPEED: Partial<Record<BatchOperation, string>> = {
  slower: "How many times slower should the audio become?",
  faster: "How many times faster should the audio become?",
};
const SOURCE = "Which field contains the audio?";
const TARGET = "Where to put the graph image."; // SPEC C4

export const BATCH_TEXTS: RunTexts = {
  title: "Run Audio Batch Operation",
  instructions: "Choose an operation and fields for the selected notes.",
  start: "Start",
  canceling: "Cancel requested; stopping after the current note.",
  // The file stands in the status above; here the original always says "no audio".
  progress: (processed, total, failures) => `Processed ${processed}/${total} notes. Current audio: no audio. Failures: ${failures}.`,
};

type FieldKey = "source_field" | "target_field" | "audio_target_field" | "graph_target_field";

export class BatchForm implements RunForm {
  readonly node = h("div", { class: "sae-grid" });
  readonly total: number;
  private operation: BatchOperation = "graph";
  private preset: BatchPreset | undefined;
  private quick: QuickSettings;
  private fields: Record<FieldKey, string>;
  private options: Option[];
  private top: HTMLElement;

  constructor(private view: BatchView) {
    this.total = view.notes;
    this.quick = { ...view.quick };
    this.preset = view.presets[0];
    this.options = view.groups.flatMap((group) => group.fields.map((name) => [name, `${group.name} / ${name}`] as const));
    const first = this.options[0]?.[0] ?? "";
    this.fields = { source_field: first, target_field: first, audio_target_field: first, graph_target_field: first };
    const offered = OPERATIONS.filter(([value]) => value !== "preset" || view.presets.length > 0);
    const operation = select("Operation", "batch-operation", offered, this.operation);
    operation.addEventListener("change", () => {
      this.operation = operation.value as BatchOperation;
      this.build();
    });
    const help = "What do you want to do to the audio?";
    this.top = field("Operation", operation, { help, tip: help });
    this.build();
  }

  missing(): string {
    if (!this.fields.source_field) return "Choose the source field that contains audio.";
    return this.operation === "preset" && !this.preset ? "Fill in the required fields before starting." : "";
  }

  starting(): string {
    return `Starting ${OPERATIONS.find(([value]) => value === this.operation)?.[1]} batch...`;
  }

  request(): DialogCommand {
    const { operation, preset, fields } = this;
    const start = { cmd: "batch-start", operation, source_field: fields.source_field, parameters: this.parameters() } as const;
    if (operation === "graph") return { ...start, target_field: fields.target_field };
    if (operation !== "preset" || !preset) return start;
    return {
      ...start,
      preset_id: preset.id,
      ...(preset.transforms && { audio_target_field: fields.audio_target_field }),
      ...(preset.graph && { graph_target_field: fields.graph_target_field }),
    };
  }

  // Only what the operation uses, by the names of a preset's step.
  private parameters(): Record<string, unknown> {
    const quick = this.quick;
    switch (this.operation) {
      case "slower":
      case "faster":
        return { speed_step: quick.speed_step };
      case "volume_down":
      case "volume_up":
        return { volume_step_db: quick.volume_step_db };
      case "convert":
        return { target_format: quick.output_format };
      case "denoise":
        return { denoise_algorithm: quick.denoise_algorithm, ...(quick.denoise_algorithm === "dpdfnet" && { [LIMIT]: quick[LIMIT] }) };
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

  // The first control stays, as the user is in it; the rest belongs to the operation.
  private build(): void {
    const { operation, preset } = this;
    const running = operation === "preset";
    this.node.replaceChildren(
      ...[
        this.top,
        running && this.presetField(),
        this.fieldChoice("source_field", "Source field", "batch-source-field", SOURCE),
        operation === "graph" && this.fieldChoice("target_field", "Target field", "batch-target-field", TARGET),
        running && preset?.transforms && this.fieldChoice("audio_target_field", "Audio target field", "batch-audio-target-field"),
        running && preset?.graph && this.fieldChoice("graph_target_field", "Graph target field", "batch-graph-target-field"),
        ...this.settings(),
      ].filter((node): node is HTMLElement => node instanceof HTMLElement),
    );
  }

  private fieldChoice(key: FieldKey, name: string, testId: string, help = ""): HTMLElement {
    const node = select(name, testId, this.options, this.fields[key]);
    node.addEventListener("change", () => (this.fields[key] = node.value));
    return field(name, node, { help, tip: help });
  }

  private presetField(): HTMLElement {
    const node = select("Preset", "batch-preset", this.view.presets.map(({ id, name }) => [id, name] as const), this.preset?.id ?? "");
    node.addEventListener("change", () => {
      this.preset = this.view.presets.find(({ id }) => id === node.value);
      this.build();
      this.node.querySelector<HTMLElement>('[data-testid="batch-preset"]')?.focus();
    });
    return field("Preset", node);
  }

  private settings(): HTMLElement[] {
    const quick = this.quick;
    switch (this.operation) {
      case "slower":
      case "faster":
        return [
          field("Speed factor", number(quick.speed_step, { range: [1.01, 5], step: 0.01, unit: "x", before: true, testId: "batch-speed-step" }, (value) => (quick.speed_step = value)), {
            tip: SPEED[this.operation],
          }),
        ];
      case "volume_down":
      case "volume_up": {
        const name = "Volume step (dB)";
        const input = number(quick.volume_step_db, { range: [1, 40], step: 0.5, unit: "dB", testId: "batch-volume-step-db" }, (value) => (quick.volume_step_db = value));
        return [field(name, input, { tip: name })];
      }
      case "convert": {
        const name = "Default convert format";
        const formats = ["source", ...FORMATS.map(([format]) => format)] as const;
        const node = select(name, "batch-output-format", formats.map((format) => [format, formatLabel(format)] as const), quick.output_format);
        node.addEventListener("change", () => (quick.output_format = node.value as QuickSettings["output_format"]));
        return [field(name, node, { tip: name })];
      }
      case "denoise":
        return this.denoise();
      case "reduce_size":
        return this.compress();
      case "remove_pauses":
        return this.pauses();
      default:
        return [];
    }
  }

  private denoise(): HTMLElement[] {
    const show = (): void => void (limit.hidden = this.quick.denoise_algorithm !== "dpdfnet");
    const { algorithm, limit } = denoiseFields(this.quick, IDS, "Suppressor", () => show());
    show();
    algorithm.lastElementChild!.classList.add("sae-wrap");
    return [algorithm, limit];
  }

  private compress(): HTMLElement[] {
    const { level, details } = compressFields(this.quick, IDS, true);
    return [level, details];
  }

  private pauses(): HTMLElement[] {
    const { level, detector, details } = pauseFields(this.quick, IDS);
    return [level, detector, details];
  }
}
