// The size setting (SPEC C21): CSS zoom on our own controls. Everything in them counts in their own pixels; pointers and
// the window count in the page's.
const VARIABLE = "--sae-size";

/** Sets the size of all our controls on the page; 1 is the usual one. */
export function setSize(size: number): void {
  const { style } = document.documentElement;
  if (size === 1) style.removeProperty(VARIABLE);
  else style.setProperty(VARIABLE, String(size));
}

export const sizeNow = (): number => Number(document.documentElement.style.getPropertyValue(VARIABLE)) || 1;

/** What an element is in: Chromium gives an enlarged element's box in its own pixels up to 127, then in the page's. */
const ownBoxes = (): boolean => !("currentCSSZoom" in Element.prototype);

/** The box of one of our controls in its own pixels. */
export function boxOf(node: Element): { left: number; top: number; right: number; bottom: number; width: number; height: number } {
  const rect = node.getBoundingClientRect();
  const size = sizeNow();
  if (size === 1 || ownBoxes()) return rect;
  const { left, top, right, bottom, width, height } = rect;
  return { left: left / size, top: top / size, right: right / size, bottom: bottom / size, width: width / size, height: height / size };
}
