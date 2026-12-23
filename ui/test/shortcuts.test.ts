// Settings, Shortcuts (SPEC C20): what a key press makes, which ones are refused, and what Save sends.
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SettingsConfig } from "../src/shared/contracts";
import { ShortcutsTab } from "../src/dialogs/settings-shortcuts";
import { keyText, pressedKeys } from "../src/shared/keys";

const KEYS = { play: "Ctrl+Shift+Space", graph: "Ctrl+Shift+G", undo: "Ctrl+Shift+Z", redo: "Ctrl+Shift+Y" };
const press = (key: string, code: string, held: KeyboardEventInit = {}) => new KeyboardEvent("keydown", { key, code, bubbles: true, cancelable: true, ...held });
let config: SettingsConfig;

const field = (command: string) => document.querySelector<HTMLInputElement>(`[data-testid="shortcut-${command}"]`)!;
const note = (command: string) => document.getElementById(`shortcut-${command}-note`)!.textContent;
const click = (id: string) => document.querySelector<HTMLElement>(`[data-testid="shortcut-${id}"]`)!.click();
const type = (command: string, event: KeyboardEvent) => {
  field(command).focus();
  field(command).dispatchEvent(event);
};

beforeEach(() => {
  vi.restoreAllMocks();
  config = { keyboard_shortcuts: {} } as SettingsConfig;
  document.body.replaceChildren(new ShortcutsTab(config, KEYS).node);
});

describe("A key press", () => {
  it("is written as Qt writes it", () => {
    expect(pressedKeys(press("Z", "KeyZ", { ctrlKey: true, shiftKey: true }))).toBe("Ctrl+Shift+Z");
    expect(pressedKeys(press("y", "KeyZ", { ctrlKey: true }))).toBe("Ctrl+Y"); // a German keyboard
    expect(pressedKeys(press("я", "KeyZ", { ctrlKey: true, altKey: true }))).toBe("Ctrl+Alt+Z"); // a Russian one
    expect(pressedKeys(press("!", "Digit1", { ctrlKey: true, shiftKey: true }))).toBe("Ctrl+Shift+1");
    expect(pressedKeys(press(" ", "Space", { ctrlKey: true }))).toBe("Ctrl+Space");
    expect(pressedKeys(press("F6", "F6"))).toBe("F6");
    expect(pressedKeys(press("ArrowLeft", "ArrowLeft", { altKey: true }))).toBe("Alt+Left");
    for (const typed of [press("a", "KeyA"), press("A", "KeyA", { shiftKey: true }), press("Control", "ControlLeft", { ctrlKey: true })]) expect(pressedKeys(typed)).toBeNull();
  });

  it("on a Mac has Command where the others have Ctrl, and shows Apple's signs", () => {
    vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
    expect(pressedKeys(press("j", "KeyJ", { metaKey: true, shiftKey: true }))).toBe("Ctrl+Shift+J");
    expect(pressedKeys(press("j", "KeyJ", { ctrlKey: true }))).toBe("Meta+J");
    expect(keyText("Ctrl+Shift+J")).toBe("⌘⇧J");
  });
});

describe("The Shortcuts tab", () => {
  it("shows the defaults, and keeps only what differs from them", () => {
    expect([field("play").value, field("undo").value, field("faster").value]).toEqual(["Ctrl+Shift+Space", "Ctrl+Shift+Z", ""]);
    type("faster", press("E", "KeyE", { ctrlKey: true, shiftKey: true }));
    expect([field("faster").value, config.keyboard_shortcuts]).toEqual(["Ctrl+Shift+E", { faster: "Ctrl+Shift+E" }]);
    click("play-off");
    expect([field("play").value, config.keyboard_shortcuts]).toEqual(["", { faster: "Ctrl+Shift+E", play: "" }]);
    click("play-default");
    click("faster-default");
    expect([field("play").value, field("faster").value, config.keyboard_shortcuts]).toEqual(["Ctrl+Shift+Space", "", {}]);
  });

  it("refuses keys that another button or Anki has, and keys that type text", () => {
    type("faster", press("Z", "KeyZ", { ctrlKey: true, shiftKey: true }));
    expect(note("faster")).toBe("Ctrl+Shift+Z is taken: Undo has it.");
    type("faster", press("b", "KeyB", { ctrlKey: true }));
    expect(note("faster")).toBe("Ctrl+B is taken: Anki uses it itself.");
    type("faster", press("b", "KeyB"));
    expect(note("faster")).toBe("Use Ctrl, Alt or Command with it: this key types text.");
    expect(config.keyboard_shortcuts).toEqual({});
    click("undo-off");
    type("faster", press("Z", "KeyZ", { ctrlKey: true, shiftKey: true }));
    expect([note("faster"), config.keyboard_shortcuts]).toEqual(["", { undo: "", faster: "Ctrl+Shift+Z" }]);
    click("undo-default");
    expect([note("undo"), field("undo").value]).toEqual(["Ctrl+Shift+Z is taken: Faster has it.", ""]);
  });

  it("lets Tab go on and Escape leave the field as it was", () => {
    const tab = press("Tab", "Tab");
    type("play", tab);
    expect(tab.defaultPrevented).toBe(false);
    type("play", press("Escape", "Escape"));
    expect([field("play").value, document.activeElement === field("play")]).toEqual(["Ctrl+Shift+Space", false]);
  });
});
