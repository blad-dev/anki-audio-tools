// The pictures beside dialogs.js (/_addons/<package>/web/), which the page loads only when it shows them.
const HERE = ((document.currentScript as HTMLScriptElement | null)?.src || "").replace(/[^/]*$/, "");

export const asset = (name: string): string => HERE + name;

/** The size a moving picture is drawn for: its tooltip's place is known before it has loaded. */
const DEMOS: Readonly<Record<string, readonly [number, number]>> = {
  "demo-marker-shift.gif": [800, 180],
  "demo-chorusing.gif": [800, 276],
  "demo-shorten-pauses.gif": [800, 264],
};

export function demo(name: string): HTMLImageElement {
  const [width, height] = DEMOS[name];
  const node = new Image(width, height);
  node.alt = "";
  node.src = asset(name);
  return node;
}
