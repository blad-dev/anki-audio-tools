// Settings, Presets tab: chains of operations with settings of their own, and a graph of the result (F-SET-03).
import type { BatchOperation, PauseAggressiveness, PauseDetector, PresetConfig, SettingsConfig } from "../shared/contracts";
import { DROPOUTS, GRAPH_CHOICES, GRAPH_TEXT, clampDropouts } from "../editor/graph-options";
import { DETECTORS, FORMATS, LIMIT, LIMITS, METHODS, PAUSE_LENGTHS, PAUSE_LEVELS, PREPROCESS, SUPPRESSORS, THRESHOLDS, pauseNumber, pausePreset } from "../editor/options";
import { svgIcon } from "../editor/icons";
import { button, h } from "../editor/popover";
import { formatLabel, levelLabel } from "../editor/shared";
import { check, choices, labelled, number } from "./form";
import { draggable } from "./drag";
import { SPEED, operationLabel, stepParameters, type Parameters } from "./operations";
import { ListTab, action, chooser, copyOf, newId, tipped, type ListTexts } from "./settings-list";
import { t } from "../shared/t";

const TEXTS: ListTexts = {
  slug: "preset",
  title: t`Presets`,
  summary: t`Here you can create a sequence of audio operations and save it as a preset. For example, you can denoise the audio, shorten pauses, and then make it louder.`,
  list: t`Processing presets`,
  editor: t`Preset editor`,
  choose: t`Click a preset here to edit its name, steps, and graph output.`,
  add: [t`Add preset`, t`Create a new preset.`],
  none: t`No presets yet.`,
  unnamed: t`Unnamed preset`,
  nameTip: t`Name this preset so it is easy to find in the editor and Browser batch tools.`,
  copyTip: t`Copy this preset before experimenting with changes.`,
  deleteTip: t`Delete this preset from Settings, editor quick actions, Browser batch, and trigger choices.`,
};
const TRANSFORMS = (["denoise", "remove_pauses", "convert", "slower", "faster", "volume_down", "volume_up", "loudness"] as const).map((operation) => [operation, operationLabel(operation)] as const);
const PAUSE_NUMBERS = ["pause_threshold", "pause_min_silence_seconds", "pause_min_speech_seconds"] as const;
const GRAPH_KEYS = ["graph_voice_range", "graph_recording_condition", "graph_smoothness", DROPOUTS.key, "graph_voice_lock"] as const;

const GRIP = svgIcon("grip-vertical", [9, 15].flatMap((x) => [5, 12, 19].map((y) => `<circle cx="${x}" cy="${y}" r="1"/>`)).join(""));

type Step = PresetConfig["steps"][number];

export const graphParameters = (config: SettingsConfig): Parameters => Object.fromEntries(GRAPH_KEYS.map((key) => [key, config[key]]));

/** The settings a step is read with: its own, and the window's for what it leaves out. */
export function withOwn(operation: BatchOperation | null, config: SettingsConfig, own: Parameters): Parameters {
  const detector = (own.pause_detection_algorithm ?? config.pause_detection_algorithm) as PauseDetector;
  const all = operation === "graph" ? graphParameters(config) : stepParameters(operation, { ...config, pause_detection_algorithm: detector });
  return Object.fromEntries(Object.entries(all).map(([key, value]) => [key, own[key] ?? value]));
}

export class PresetsTab extends ListTab<PresetConfig> {
  private adding: BatchOperation = "denoise";

  constructor(private config: SettingsConfig) {
    super(config.audio_processing_presets, TEXTS);
    this.build();
  }

  protected create = (): PresetConfig => ({
    id: newId("preset"),
    name: this.unique(t`New preset`),
    steps: [this.step("denoise")],
    graph: { enabled: false, parameters: graphParameters(this.config) },
  });

  protected copy(preset: PresetConfig): PresetConfig {
    const { steps, graph } = copyOf(preset);
    return { id: newId("preset"), name: this.unique(t`${preset.name} Copy`), steps: steps.map((step) => ({ ...step, id: newId("step") })), graph };
  }

  protected about({ steps, graph }: PresetConfig): string {
    return `${steps.length} / ${graph.enabled ? t`Graph` : t`No graph`}`;
  }

  protected wrong(): string[] {
    const found: string[] = [];
    const names = new Map<string, number>();
    for (const { name, steps, graph } of this.items) {
      const key = name.trim().toLowerCase();
      if (key) names.set(key, (names.get(key) ?? 0) + 1);
      else found.push(t`Preset names cannot be empty.`);
      if (!steps.length && !graph.enabled) found.push(t`${name.trim() || "?"} needs at least one step or graph output.`);
    }
    for (const [name, count] of names) if (count > 1) found.push(t`Preset name is duplicated: ${name}.`);
    return found;
  }

  protected beside(): null {
    return null;
  }

  protected parts(preset: PresetConfig): HTMLElement[] {
    const { steps } = preset;
    const operation = chooser(t`Add step operation`, "preset-add-step-operation", TRANSFORMS, this.adding, "", (value) => (this.adding = value as BatchOperation)).lastElementChild!;
    const add = (): void => {
      steps.push(this.step(this.adding));
      this.build();
    };
    return [
      h(
        "div",
        { class: "sae-preset-part" },
        h("div", { class: "sae-preset-heading" }, h("h4", {}, t`Steps`), h("span", {}, t`Run transform steps in order, then optionally draw a graph from the result.`)),
        h("div", { class: "sae-preset-actions" }, h("span", { title: t`Choose the operation you want to add next.` }, operation), action(t`Add step`, "preset-add-step", t`Add the selected operation to the end of this preset.`, add)),
        h("div", { class: "sae-preset-steps" }, ...steps.map((step, index) => this.stepEditor(steps, step, index))),
      ),
      this.graph(preset),
    ];
  }

  private step(operation: BatchOperation): Step {
    return { id: newId("step"), operation, parameters: stepParameters(operation, this.config) };
  }

  private stepEditor(steps: Step[], step: Step, index: number): HTMLElement {
    const id = `preset-step-${index}`;
    const move = (to: number): void => {
      steps.splice(index, 1);
      steps.splice(to, 0, step);
      this.build(`preset-step-${to}-move`);
    };
    const grip = button({ class: "sae-grip", "aria-label": t`Move this step`, "data-testid": `${id}-move`, ...(steps.length < 2 && { disabled: "" }) });
    grip.innerHTML = GRIP;
    grip.addEventListener("keydown", ({ key }) => {
      const to = index + (key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : NaN);
      if (steps[to]) move(to);
    });
    const remove = (): void => {
      steps.splice(index, 1);
      this.build();
    };
    const operation = chooser(t`Operation`, `${id}-operation`, TRANSFORMS, step.operation, t`Choose what this step does to the audio.`, (value) => {
      step.operation = value as BatchOperation;
      step.parameters = stepParameters(step.operation, this.config);
      this.build();
    });
    const node = h(
      "section",
      { class: "sae-preset-step", "data-testid": id },
      h(
        "header",
        {},
        h("span", { title: t`Drag this step to another place, or move it with the arrow keys.` }, grip),
        h("strong", {}, `${index + 1}. ${operationLabel(step.operation)}`),
        h(
          "span",
          { class: "sae-preset-actions" },
          action(t`Remove`, `${id}-remove`, t`Remove this step from the preset.`, remove),
        ),
      ),
      h("div", { class: "sae-cells" }, operation, ...this.settings(step, id)),
    );
    draggable(grip, node, move);
    return node;
  }

  // Shown as the step runs; written into it only once they are changed.
  private settings(step: Step, id: string): HTMLElement[] {
    const { operation } = step;
    const values = withOwn(operation, this.config, step.parameters);
    const set = (own: Parameters): void => void Object.assign(step.parameters, own);
    const amount = (key: string, name: string, tip: string, range: readonly [number, number], by: number, testId = key.replaceAll("_", "-")): HTMLElement =>
      tipped(labelled(name, number(values[key] as number, { range, step: by, testId: `${id}-${testId}` }, (value) => set({ [key]: value }))), tip);
    switch (operation) {
      case "convert": {
        const formats = (["source", ...FORMATS.map(([format]) => format)] as const).map((format) => [format, formatLabel(format)] as const);
        return [chooser(t`Default convert format`, `${id}-format`, formats, values.target_format as string, t`Choose the audio format this step should write.`, (value) => set({ target_format: value }))];
      }
      case "denoise": {
        const algorithm = choices<string>(t`Default denoise algorithm`, `${id}-denoise`, SUPPRESSORS, values.denoise_algorithm as string, (value) => {
          set({ denoise_algorithm: value });
          this.build();
        });
        const levels = LIMITS.map(([value, level, tip]) => [value, levelLabel(level), tip] as const);
        const limit = (): HTMLElement => choices<number>(t`Cleaning strength`, `${id}-dpdfnet`, levels, values[LIMIT] as number, (value) => set({ [LIMIT]: value }));
        return [
          tipped(algorithm, t`Choose the noise reduction engine for this step.`),
          ...(values.denoise_algorithm === "dpdfnet" ? [tipped(limit(), t`Choose how strongly the noise is reduced. Stronger settings remove more noise but can change the voice more.`)] : []),
        ];
      }
      case "remove_pauses":
        return this.pauses(values, set, amount, id);
      case "slower":
      case "faster":
        return [amount("speed_step", t`Speed factor`, SPEED[operation]!, [1.01, 5], 0.01)];
      case "volume_down":
      case "volume_up":
        return [amount("volume_step_db", t`Volume step (dB)`, t`Choose how many decibels each volume step should add or remove.`, [1, 40], 0.5)];
      default:
        return []; // Same Loudness
    }
  }

  private pauses(
    values: Parameters,
    set: (own: Parameters) => void,
    amount: (key: string, name: string, tip: string, range: readonly [number, number], by: number, testId?: string) => HTMLElement,
    id: string,
  ): HTMLElement[] {
    const detector = values.pause_detection_algorithm as PauseDetector;
    const level = values.pause_aggressiveness as PauseAggressiveness;
    // A level's numbers are the detector's own: decibels for one are no probability for the other.
    const apply = (by: PauseDetector, to: PauseAggressiveness): void => {
      const [threshold, silence, speech, cleaned] = pausePreset(by, to);
      set({
        pause_aggressiveness: to,
        pause_detection_algorithm: by,
        pause_threshold: threshold,
        pause_min_silence_seconds: silence,
        pause_min_speech_seconds: speech,
        pause_preprocess_denoise: cleaned,
      });
      this.build();
    };
    const levels = PAUSE_LEVELS.map(([value, tip]) => [value, levelLabel(value), tip] as const);
    // The original names the threshold in decibels here, whichever the detector.
    const { label, help } = THRESHOLDS.silencedetect;
    const { range } = THRESHOLDS[detector];
    const [threshold, ...lengths] = PAUSE_NUMBERS;
    return [
      tipped(
        choices(t`Shorten pauses level`, `${id}-pause-aggressiveness`, levels, level, (value) => apply(detector, value)),
        t`Choose how boldly the pause remover cuts silence.`,
      ),
      chooser(t`Pause detection`, `${id}-pause-detector`, DETECTORS.map(([value, text]) => [value, `${text} (${METHODS[value]})`] as const), detector, t`Choose how pauses are detected before they are shortened.`, (value) => apply(value as PauseDetector, level)),
      amount(threshold, label, help, range, 0.01),
      ...lengths.map((key, index) => {
        const spec = PAUSE_LENGTHS[index]!;
        return amount(key, spec.label, spec.help, [pauseNumber(spec, 0), spec.range[1]], spec.step);
      }),
      tipped(
        check(PREPROCESS[0], `${id}-pause-preprocess`, values.pause_preprocess_denoise as boolean, "", (value) => set({ pause_preprocess_denoise: value })),
        PREPROCESS[1],
      ),
    ];
  }

  private graph({ graph }: PresetConfig): HTMLElement {
    const enabled = check(t`Create graph`, "preset-graph-enabled", graph.enabled, t`Create a pitch and intensity graph after the audio edits finish.`, (value) => {
      graph.enabled = value;
      this.build();
    });
    const values = withOwn("graph", this.config, graph.parameters);
    const controls = GRAPH_KEYS.map((key) => {
      const set = (value: unknown): void => void (graph.parameters[key] = value);
      const testId = `preset-${key.replaceAll("_", "-")}`;
      if (key === DROPOUTS.key) {
        const input = number(values[key] as number, { range: [DROPOUTS.min, DROPOUTS.max], step: DROPOUTS.step, testId }, (value) => set(clampDropouts(value)));
        return tipped(labelled(t`Connect holes in graph shorter than (ms)`, input), GRAPH_TEXT.connectNote);
      }
      const { title, note, options } = GRAPH_CHOICES.find((one) => one.key === key)!;
      const smooth = key === "graph_smoothness";
      return chooser(
        smooth ? t`Graph smoothness` : title,
        testId,
        options.map(([value, text]) => [value, text] as const),
        values[key] as string,
        smooth ? t`Choose how smooth the graph should look. Smoother graphs are easier to read, while raw graphs show more detail.` : note,
        set,
      );
    });
    return h("div", { class: "sae-preset-part" }, enabled, graph.enabled ? h("div", { class: "sae-cells" }, ...controls) : null);
  }
}
