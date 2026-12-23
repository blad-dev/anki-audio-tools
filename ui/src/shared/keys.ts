// Key combinations (SPEC C20), written as Python and Qt write them: "Ctrl+Shift+Z", where Ctrl is a Mac's Command key.
import { t } from "./t";

export const isMac = (): boolean => /mac/i.test(navigator.platform);

const NAMES: Readonly<Record<string, string>> = { Ctrl: t`Ctrl`, Shift: t`Shift`, Alt: "Alt", Meta: "Win", Space: t`Space`, Left: "←", Right: "→", Up: "↑", Down: "↓", PgUp: "PgUp", PgDown: "PgDn" };
const MAC: Readonly<Record<string, string>> = { ...NAMES, Ctrl: "⌘", Shift: "⇧", Alt: "⌥", Meta: "⌃" };

/** The combination as the user's keyboard has it. */
export function keyText(keys: string): string {
  const mac = isMac();
  return keys
    .split("+")
    .map((key) => (mac ? MAC : NAMES)[key] ?? key)
    .join(mac ? "" : "+");
}

const NAMED: Readonly<Record<string, string>> = { " ": "Space", ArrowLeft: "Left", ArrowRight: "Right", ArrowUp: "Up", ArrowDown: "Down", Home: "Home", End: "End", PageUp: "PgUp", PageDown: "PgDown", Insert: "Ins" };

/** The combination a key press makes; null while it is none: only Shift is down, or a key that types text. */
export function pressedKeys(event: KeyboardEvent): string | null {
  const { key, code } = event;
  const digit = /^(?:Digit|Numpad)(\d)$/.exec(code)?.[1];
  const letter = /^[a-z]$/i.test(key) ? key.toUpperCase() : /^Key([A-Z])$/.exec(code)?.[1]; // Cyrillic: the key's place
  const main = NAMED[key] ?? (code === "Space" ? "Space" : /^F(?:[1-9]|1[0-2])$/.test(key) ? key : (digit ?? letter));
  if (!main) return null;
  const mac = isMac();
  const [command, control] = mac ? [event.metaKey, event.ctrlKey] : [event.ctrlKey, event.metaKey];
  if (!command && !control && !event.altKey && !/^F\d/.test(main)) return null;
  return [control && "Meta", command && "Ctrl", event.altKey && "Alt", event.shiftKey && "Shift", main].filter(Boolean).join("+");
}
