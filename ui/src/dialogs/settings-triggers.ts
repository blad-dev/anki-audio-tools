// Settings, Triggers tab: rules that run an operation or a preset when a note is added or edited (F-SET-04).
import type { BatchOperation, NoteTypesEvent, PresetConfig, SettingsConfig, TriggerConfig } from "../shared/contracts";
import { h } from "../editor/popover";
import { labelled } from "./form";
import { OPERATIONS } from "./operations";
import { ListTab, chooser, copyOf, newId, tipped, type ListTexts } from "./settings-list";
import { withOwn } from "./settings-presets";

type NoteType = NoteTypesEvent["note_types"][number];

const TEXTS: ListTexts = {
  slug: "trigger",
  title: "Triggers",
  heading: "Trigger rules",
  summary: "Create rules that run audio operations automatically when you add or edit notes.",
  list: "Trigger rules",
  editor: "Trigger rule editor",
  choose: "Click a rule here to edit when it runs and what it does.",
  add: ["Add trigger", "Create a new automatic rule."],
  none: "No trigger rules yet.",
  unnamed: "Unnamed trigger",
  nameTip: "Name this rule so you can recognize it later.",
  copyTip: "Make a copy of this rule so you can change it safely.",
  deleteTip: "Delete this automatic rule.",
};
const SINGLE = OPERATIONS.filter(([operation]) => operation !== "preset");

const presetOf = (rule: TriggerConfig, presets: PresetConfig[]) => presets.find((preset) => preset.id === rule.preset_id);
const draws = (rule: TriggerConfig, presets: PresetConfig[]): boolean => (rule.action_type === "operation" ? rule.operation === "graph" : !!presetOf(rule, presets)?.graph.enabled);

/** Only a rule that draws a graph has a field for it; its preset may have lost its graph since. */
export function settleRules(config: SettingsConfig): void {
  for (const rule of config.audio_trigger_rules) if (rule.target_field !== null && !draws(rule, config.audio_processing_presets)) rule.target_field = null;
}

export class TriggersTab extends ListTab<TriggerConfig> {
  protected create: (() => TriggerConfig) | undefined;
  private noteTypes: readonly NoteType[] | undefined;

  constructor(
    private config: SettingsConfig,
    noteTypes: readonly NoteType[] | undefined,
  ) {
    super(config.audio_trigger_rules, TEXTS);
    this.know(noteTypes);
  }

  /** The collection's note types, which may arrive once the tab is shown: until then no rule can be made. */
  know(noteTypes: readonly NoteType[] | undefined): void {
    this.noteTypes = noteTypes;
    this.create = noteTypes && (() => this.newRule(noteTypes[0]));
    this.build();
  }

  protected copy(rule: TriggerConfig): TriggerConfig {
    return { ...copyOf(rule), id: newId("trigger"), name: `${rule.name} Copy` };
  }

  protected about(rule: TriggerConfig): string {
    const does = rule.action_type === "preset" ? (presetOf(rule, this.config.audio_processing_presets)?.name ?? "Missing preset") : (rule.operation ?? "operation");
    return `${rule.event} / ${does}`;
  }

  protected wrong(): string[] {
    const presets = this.config.audio_processing_presets;
    return this.items.flatMap((rule) => {
      const label = rule.name || "Trigger";
      const { source_field: source, target_field: target } = rule;
      const fields = this.fieldsOf(rule);
      const gone = (field: string): boolean => !!fields && !fields.includes(field);
      return [
        !rule.name.trim() && "Trigger names cannot be empty.",
        this.noteTypes && !fields && `${label} has an unavailable note type.`,
        !source && `${label} needs a source field.`,
        source && gone(source) && `${label} source field is unavailable.`,
        rule.action_type === "preset" && !presetOf(rule, presets) && `${label} needs a preset.`,
        draws(rule, presets) && !target && `${label} needs a graph target field.`,
        draws(rule, presets) && target && gone(target) && `${label} graph target field is unavailable.`,
      ].filter((text): text is string => !!text);
    });
  }

  protected beside(rule: TriggerConfig): HTMLElement {
    const box = h("input", { type: "checkbox", "data-testid": "trigger-enabled" });
    box.checked = rule.enabled;
    box.addEventListener("change", () => (rule.enabled = box.checked));
    return tipped(labelled("Enabled", box), "Turn this rule on or off without deleting it.");
  }

  protected parts(rule: TriggerConfig): HTMLElement[] {
    const presets = this.config.audio_processing_presets;
    const change = (values: Partial<TriggerConfig>): void => {
      Object.assign(rule, values);
      this.settle(rule);
      this.build();
    };
    const single = rule.action_type === "operation";
    const known = this.noteTypes ?? [{ ...rule.note_type, fields: [rule.source_field, ...(rule.target_field ? [rule.target_field] : [])] }];
    const fields = (known.find((type) => sameType(type, rule))?.fields ?? []).map((name) => [name, name] as const);
    const key = (type: { id: number | null; name: string }): string => String(type.id ?? type.name);
    return [
      h(
        "div",
        { class: "sae-cells" },
        chooser(
          "Event",
          "trigger-event",
          [["add", "Add"], ["edit", "Edit"]],
          rule.event,
          "Choose when this rule should run: when you add a note or when you edit one.",
          (event) => change({ event: event as TriggerConfig["event"] }),
        ),
        chooser(
          "Note type",
          "trigger-note-type",
          known.map((type) => [key(type), type.name] as const),
          key(known.find((type) => sameType(type, rule)) ?? rule.note_type),
          "Choose the note type this rule applies to.",
          (value) => {
            const { id, name, fields } = known.find((type) => key(type) === value)!;
            const { source_field: source, target_field: target } = rule;
            change({ note_type: { id, name }, source_field: fields.includes(source) ? source : (fields[0] ?? ""), target_field: target && fields.includes(target) ? target : null });
          },
        ),
        chooser("Source field", "trigger-source-field", fields, rule.source_field, "Choose the field that contains the audio you want to process.", (field) => change({ source_field: field })),
      ),
      h(
        "div",
        { class: "sae-cells" },
        chooser(
          "Action",
          "trigger-action-type",
          [["operation", "Single operation"], ["preset", "Preset"]],
          rule.action_type,
          "Choose what should happen automatically: one quick operation or a saved preset.",
          (type) => change(type === "operation" ? { action_type: type, operation: "convert", preset_id: null } : { action_type: "preset", operation: null, preset_id: presets[0]?.id ?? null }),
        ),
        single
          ? chooser("Operation", "trigger-operation", SINGLE, rule.operation ?? "convert", "Choose the one audio operation this rule should run.", (operation) => change({ operation, parameters: {} }))
          : chooser("Preset", "trigger-preset", presets.map(({ id, name }) => [id, name] as const), rule.preset_id ?? "", "Choose the saved preset this trigger should run.", (id) => change({ preset_id: id || null })),
        draws(rule, presets)
          ? chooser("Target field", "trigger-target-field", [["", "Choose field"], ...fields], rule.target_field ?? "", "Choose where to put the graph if this action creates one.", (field) => change({ target_field: field || null }))
          : null,
      ),
    ];
  }

  private newRule(type: NoteType | undefined): TriggerConfig {
    const rule: TriggerConfig = {
      id: newId("trigger"),
      name: this.unique("New trigger"),
      enabled: true,
      event: "add",
      note_type: { id: type?.id ?? null, name: type?.name ?? "" },
      source_field: type?.fields[0] ?? "",
      action_type: "operation",
      operation: "convert",
      preset_id: null,
      target_field: null,
      parameters: {},
    };
    this.settle(rule);
    return rule;
  }

  // A rule keeps the settings its operation runs with, as they are when it is made.
  private settle(rule: TriggerConfig): void {
    rule.parameters = rule.action_type === "preset" ? {} : withOwn(rule.operation as BatchOperation, this.config, rule.parameters);
    if (!draws(rule, this.config.audio_processing_presets)) rule.target_field = null;
  }

  private fieldsOf(rule: TriggerConfig): readonly string[] | undefined {
    return this.noteTypes?.find((type) => sameType(type, rule))?.fields;
  }
}

function sameType(type: { id: number | null; name: string }, { note_type: wanted }: TriggerConfig): boolean {
  return wanted.id !== null && type.id !== null ? type.id === wanted.id : type.name === wanted.name;
}
