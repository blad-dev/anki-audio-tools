// The Export dialog's form: what to make, where to, and of which fields (F-EXP-03). The look and the texts are the
// original's (settings_ui/src/batch/BatchExportControls.svelte).
import type { DialogCommand, ExportMode, ExportView } from "../shared/contracts";
import { button, h } from "../editor/popover";
import { number } from "./form";
import type { RunForm, RunTexts } from "./run";
import { t } from "../shared/t";

export const EXPORT_TEXTS: RunTexts = {
  title: t`Export Audio`,
  description: t`Export audio files from the selected notes. If you choose more than 50 audio files, this can get very, very slow.`,
  instructions: t`Choose fields and an export destination.`,
  start: t`Export`,
  canceling: t`Cancel requested. The current file may finish first.`,
  progress: (processed, total, failures) => t`Exported ${processed}/${total} audio files. Current audio: ${t`No audio`}. Failures: ${failures}.`,
};
const MODES: ReadonlyArray<readonly [ExportMode, string]> = [
  ["zip", t`Zip archive`],
  ["combined_mp3", t`Combined MP3`],
];

export class ExportForm implements RunForm {
  readonly node: HTMLElement;
  readonly total = 0;
  private mode: ExportMode = "zip";
  private silence = 1;
  private normalize = check("checkbox", false, "audio-export-normalize-volume");
  private path = h("input", { id: "sae-destination", readonly: "", "data-testid": "audio-export-destination" });
  private groups: Array<{ name: string; fields: Array<readonly [string, HTMLInputElement]> }>;

  constructor(view: ExportView, send: (command: DialogCommand) => void) {
    const chosen = new Map(view.chosen.map((group) => [group.name, group.fields]));
    this.groups = view.groups.map(({ name, fields }) => ({
      name,
      fields: fields.map((field) => [field, check("checkbox", chosen.get(name)?.includes(field) ?? false)] as const),
    }));
    const pause = h(
      "label",
      { hidden: "" },
      h("span", {}, t`Silence between clips`),
      number(this.silence, { range: [0, 10], step: 0.25, unit: "s", testId: "audio-export-silence" }, (value) => (this.silence = value)),
    );
    const modes = MODES.map(([mode, text]) => {
      const radio = check("radio", mode === this.mode, `audio-export-mode-${mode}`);
      radio.name = "sae-export-mode";
      radio.addEventListener("change", () => {
        if (mode !== this.mode) this.path.value = ""; // it was chosen for the other kind of file
        this.mode = mode;
        pause.hidden = mode !== "combined_mp3";
      });
      return option(radio, text);
    });
    const browse = button({ class: "sae-browse", "data-testid": "audio-export-choose-destination" }, t`Choose...`);
    browse.addEventListener("click", () => send({ cmd: "choose-destination", mode: this.mode }));
    const groups = this.groups.map(({ name, fields }) =>
      h("div", {}, h("span", {}, name), h("div", { class: "sae-options" }, ...fields.map(([field, box]) => option(box, field)))),
    );
    this.node = h(
      "div",
      { class: "sae-grid sae-export", "data-testid": "audio-export-controls" },
      h("fieldset", { class: "sae-field" }, h("legend", {}, t`Operation`), h("div", { class: "sae-options" }, ...modes)),
      h("div", { class: "sae-field" }, h("label", { for: "sae-destination" }, t`Destination`), h("div", { class: "sae-path" }, this.path, browse)),
      option(this.normalize, t`Normalize volume`),
      pause,
      h("fieldset", { class: "sae-fields" }, h("legend", {}, t`Fields`), h("div", { class: "sae-groups" }, ...groups)),
    );
  }

  missing(): string {
    if (!this.path.value) return t`Choose where the exported audio should go first.`;
    return this.fields().length ? "" : t`Choose at least one field to export.`;
  }

  request(): DialogCommand {
    return {
      cmd: "export-start",
      mode: this.mode,
      destination: this.path.value,
      fields: this.fields(),
      silence_seconds: this.silence,
      normalize: this.normalize.checked,
    };
  }

  starting(): string {
    return t`Starting audio export.`;
  }

  destination(path: string): void {
    this.path.value = path;
  }

  private fields() {
    const chosen = this.groups.map(({ name, fields }) => ({ name, fields: fields.filter(([, box]) => box.checked).map(([field]) => field) }));
    return chosen.filter((group) => group.fields.length > 0);
  }
}

function check(type: "checkbox" | "radio", checked: boolean, testId = ""): HTMLInputElement {
  const node = h("input", { type });
  node.checked = checked;
  if (testId) node.dataset.testid = testId;
  return node;
}

function option(control: HTMLElement, text: string): HTMLElement {
  return h("label", { class: "sae-option" }, control, h("span", {}, text));
}

export const EXPORT_STYLE =
  ".sae-export fieldset{border:0;margin:0;min-width:0;padding:0}.sae-export legend{margin-bottom:6px;padding:0}.sae-export :is(legend,label[for]){color:var(--sae-subtle,currentColor);font-size:11px;font-weight:700}" +
  ".sae-options{display:flex;flex-wrap:wrap;gap:0 14px}.sae-export .sae-option{align-items:center;display:inline-flex;gap:5px;min-height:30px}.sae-export .sae-option input{margin:0}.sae-export .sae-option span{color:inherit;font-weight:400}" +
  ".sae-export>.sae-option{align-self:end}.sae-path{display:grid;gap:6px;grid-template-columns:minmax(0,1fr) auto}" +
  ".sae-path input{background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:6px;box-sizing:border-box;color:var(--fg,FieldText);font:inherit;font-size:11px;min-height:30px;min-width:0;padding:4px 8px;width:100%}" +
  ".sae-export .sae-browse{appearance:none;box-sizing:border-box;background:transparent;border:1px solid var(--border,ButtonBorder);border-radius:7px;color:inherit;cursor:pointer;font:inherit;font-size:11px;margin:0;min-height:30px;padding:4px 10px}" +
  ".sae-export :is(button,input):disabled{cursor:default;opacity:.7}" +
  ".sae-export .sae-fields{display:grid;gap:8px;grid-column:1/-1}.sae-groups{display:grid;gap:8px}.sae-groups>div{align-items:center;display:grid;gap:8px;grid-template-columns:minmax(92px,auto) 1fr}.sae-groups>div>span{overflow-wrap:anywhere}";
