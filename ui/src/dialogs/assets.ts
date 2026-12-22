// The pictures in the add-on's web folder, which the page loads only when it shows them. dialogs.js is there too, or in
// the folder of its language.
const HERE = ((document.currentScript as HTMLScriptElement | null)?.src || "").replace(/(\/web\/).*$/, "$1");

export const asset = (name: string): string => HERE + name;

/** The size a moving picture is drawn for: its tooltip's place is known before it has loaded. */
const DEMOS: Readonly<Record<string, readonly [number, number]>> = {
  "demo-marker-shift.webm": [800, 180],
  "demo-chorusing.webm": [800, 276],
  "demo-shorten-pauses.webm": [800, 264],
};

/** A moving picture: the original's GIFs as silent videos, a quarter of their size. */
export function demo(name: string): HTMLVideoElement {
  const node = document.createElement("video");
  [node.width, node.height] = DEMOS[name];
  node.muted = node.loop = node.autoplay = true;
  node.src = asset(name);
  return node;
}
