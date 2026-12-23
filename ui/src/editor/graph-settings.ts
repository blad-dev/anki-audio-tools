// The graph's settings bar (F-GRA-03): Speaker's voice and Connect holes, the field's own values.
import type { QuickKey } from "../shared/contracts";
import { DROPOUTS, GRAPH_CHOICES, GRAPH_TEXT, VOICES } from "./graph-options";
import type { MenuHost } from "./shared";

export class GraphSettingsBar {
  readonly node = document.createElement("div");
  private readonly voice = document.createElement("select");

  constructor(
    private readonly host: MenuHost,
    private readonly ord: number,
  ) {
    this.node.className = "sae-graph-settings";
    const voice = document.createElement("label");
    voice.append(GRAPH_CHOICES[0].title);
    const select = this.voice;
    select.dataset.saeGraphKey = "graph_voice_range";
    select.dataset.testid = `sae-graph-voice-range-${this.ord}`;
    for (const [value, label] of VOICES) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.append(option);
    }
    select.value = this.host.quickValue(this.ord, "graph_voice_range");
    this.nameVoice();
    voice.append(select);
    const holes = document.createElement("label");
    holes.title = `${GRAPH_TEXT.connect}\n${GRAPH_TEXT.connectNote}`;
    holes.append(GRAPH_TEXT.connect);
    const input = document.createElement("input");
    Object.assign(input, {
      type: "number",
      min: String(DROPOUTS.min),
      max: String(DROPOUTS.max),
      step: String(DROPOUTS.step),
    });
    input.value = String(this.host.quickValue(this.ord, DROPOUTS.key));
    input.dataset.saeGraphKey = DROPOUTS.key;
    input.dataset.testid = `sae-graph-connect-dropouts-${this.ord}`;
    const unit = document.createElement("small");
    unit.textContent = "ms";
    holes.append(input, unit);
    this.node.append(voice, holes);
  }

  // The voice's tooltip explains the one chosen.
  private nameVoice(): void {
    const [, label, about] = VOICES.find(([value]) => value === this.voice.value) ?? VOICES[0];
    this.voice.title = `${label}\n${about}`;
  }

  /** The field's values again, after new defaults (F-SPL-06) or a change. */
  sync(): void {
    this.node
      .querySelectorAll<HTMLInputElement | HTMLSelectElement>(
        "[data-sae-graph-key]",
      )
      .forEach((control) => {
        if (control === document.activeElement) return;
        control.value = String(
          this.host.quickValue(
            this.ord,
            control.dataset.saeGraphKey as QuickKey,
          ),
        );
      });
    this.nameVoice();
  }
}
