// Settings, Shortcuts (SPEC C20): a key combination for each toolbar button, or none.
import type { KeyCommand, SettingsConfig, ToolbarCommand } from "../shared/contracts";
import { TOOLBAR_COMMAND_VALUES } from "../shared/contracts";
import { BUTTONS } from "../editor/buttons";
import { icon, svgIcon } from "../editor/icons";
import { button, h } from "../editor/popover";
import { REGION_BUTTONS } from "../editor/region-buttons";
import { isMac, keyText, pressedKeys } from "../shared/keys";
import { t } from "../shared/t";

const NONE = svgIcon("x", '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>');
const RESET = svgIcon("rotate-ccw", '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>');

// What Anki's editor and windows do themselves: ours would never come, or take something away.
const TAKEN = new Set(
  (
    "Ctrl+A Ctrl+B Ctrl+C Ctrl+D Ctrl+F Ctrl+G Ctrl+H Ctrl+I Ctrl+J Ctrl+K Ctrl+L Ctrl+M Ctrl+N Ctrl+P Ctrl+Q Ctrl+R Ctrl+T Ctrl+U Ctrl+V Ctrl+W Ctrl+X Ctrl+Y Ctrl+Z " +
    "Ctrl+0 Ctrl+1 Ctrl+2 Ctrl+3 Ctrl+4 Ctrl+5 Ctrl+6 Ctrl+7 Alt+1 Alt+2 Alt+3 Alt+4 Alt+5 Alt+6 Alt+7 Alt+8 Alt+9 Ctrl+Left Ctrl+Right Ctrl+Up Ctrl+Down Ctrl+Home Ctrl+End " +
    "Ctrl+Shift+A Ctrl+Shift+B Ctrl+Shift+C Ctrl+Shift+D Ctrl+Shift+F Ctrl+Shift+H Ctrl+Shift+I Ctrl+Shift+M Ctrl+Shift+N Ctrl+Shift+P Ctrl+Shift+R Ctrl+Shift+T Ctrl+Shift+V Ctrl+Shift+X " +
    "Ctrl+Shift+Left Ctrl+Shift+Right Ctrl+Shift+Up Ctrl+Shift+Down Ctrl+Shift+Home Ctrl+Shift+End Ctrl+Alt+E Ctrl+Alt+G Ctrl+Alt+I Ctrl+Alt+N Ctrl+Alt+Shift+C Ctrl+Alt+Shift+M F1 F3 F4 F5 F7 F8 F9 F11 Shift+F9 Alt+F4 Ctrl+Space Ctrl+Ins Shift+Ins"
  ).split(" "),
);

type Command = ToolbarCommand | KeyCommand;
// Those without a button in the toolbar stand where they belong (SPEC C31).
const COMMANDS: readonly Command[] = [...TOOLBAR_COMMAND_VALUES.flatMap((command): Command[] => (command === "play" ? [command, "play-from-start"] : command === "show-recording-file" ? [command, "compare-recording", "copy-recording"] : [command])), "stop"];
const OTHERS: Readonly<Record<KeyCommand, readonly [string, string]>> = {
  "play-from-start": [t`Play from the beginning`, svgIcon("rotate-ccw", '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>')],
  "compare-recording": [t`Compare`, icon("play")],
  "copy-recording": [t`Copy yours to field`, icon("copy")],
  stop: [t`Stop what runs`, svgIcon("square", '<rect width="18" height="18" x="3" y="3" rx="2" fill="currentColor"/>')],
};

const named = (command: Command): readonly [string, string] => {
  if (command === "play-from-start" || command === "compare-recording" || command === "copy-recording" || command === "stop") return OTHERS[command];
  if (command === "copy-selection" || command === "delete-selection" || command === "delete-rest") return [REGION_BUTTONS[command][0], REGION_BUTTONS[command][2]];
  return [BUTTONS[command][0], icon(BUTTONS[command][1])];
};

export class ShortcutsTab {
  readonly node: HTMLElement;
  private readonly fields = new Map<Command, HTMLInputElement>();

  constructor(
    private readonly config: SettingsConfig,
    private readonly defaults: Readonly<Record<string, string>>,
  ) {
    this.node = h(
      "div",
      { class: "sae-stack" },
      h("h2", {}, t`Shortcuts`),
      h("p", { class: "sae-intro" }, t`Click a field and press the keys. A shortcut works on the field you are typing in, or else on the first one with audio, and also when its button is hidden.`),
      h("div", { class: "sae-shortcuts", "data-testid": "shortcuts" }, ...COMMANDS.map((command) => this.row(command))),
    );
  }

  private keysOf(command: Command): string {
    return (this.config.keyboard_shortcuts[command] as string | undefined) ?? this.defaults[command] ?? "";
  }

  private row(command: Command): HTMLElement {
    const [label, drawing] = named(command);
    const id = `shortcut-${command}`;
    const input = h("input", { type: "text", readonly: "", id, "data-testid": id, "aria-describedby": `${id}-note`, placeholder: t`None`, spellcheck: "false" });
    const note = h("span", { class: "sae-note", id: `${id}-note`, role: "status" });
    const act = (name: string, slug: string, drawing: string, keys: () => string): HTMLElement => {
      const node = button({ class: "sae-button", "data-testid": `${id}-${slug}`, title: name, "aria-label": `${label}: ${name}` });
      node.innerHTML = drawing;
      node.addEventListener("click", () => this.take(command, keys(), note));
      return node;
    };
    input.addEventListener("focus", () => {
      input.value = "";
      input.placeholder = t`Press the keys...`;
    });
    input.addEventListener("blur", () => {
      input.placeholder = t`None`;
      this.show(command);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey) return; // on to the next one
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Escape") {
        input.blur();
        return;
      }
      const keys = pressedKeys(event);
      if (keys && this.take(command, keys, note)) input.blur();
      else if (!keys && event.key.length === 1) note.textContent = t`Use Ctrl, Alt or Command with it: this key types text.`;
    });
    this.fields.set(command, input);
    this.show(command);
    const title = h("label", { for: id, class: "sae-shortcut-name" });
    title.innerHTML = drawing;
    title.append(label);
    return h(
      "div",
      { class: "sae-shortcut" },
      title,
      input,
      act(t`No shortcut`, "off", NONE, () => ""),
      act(t`Back to the default`, "default", RESET, () => this.defaults[command] ?? ""),
      note,
    );
  }

  private show(command: Command): void {
    this.fields.get(command)!.value = keyText(this.keysOf(command));
  }

  /** Gives ``command`` the combination, unless another one or Anki has it: ``note`` says so. */
  private take(command: Command, keys: string, note: HTMLElement): boolean {
    const other = keys && COMMANDS.find((each) => each !== command && this.keysOf(each) === keys);
    const mac = isMac() && ["Ctrl+Shift+Z", "Ctrl+Q", "Ctrl+Shift+Q"].includes(keys);
    note.textContent = "";
    if (other) {
      note.textContent = t`${keyText(keys)} is taken: ${named(other)[0]} has it.`;
      return false;
    }
    if (TAKEN.has(keys) || mac) {
      note.textContent = t`${keyText(keys)} is taken: Anki uses it itself.`;
      return false;
    }
    const chosen = { ...this.config.keyboard_shortcuts };
    if (keys === (this.defaults[command] ?? "")) delete chosen[command];
    else chosen[command] = keys;
    this.config.keyboard_shortcuts = chosen;
    this.show(command);
    return true;
  }
}
