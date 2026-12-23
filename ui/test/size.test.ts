// The size setting (SPEC C21): an enlarged control's box in its own pixels, whichever way the browser counts.
import { afterEach, describe, expect, it, vi } from "vitest";

import { boxOf, setSize, sizeNow } from "../src/editor/size";

const node = document.createElement("div");
const measured = (left: number, top: number, width: number, height: number) =>
  vi.spyOn(node, "getBoundingClientRect").mockReturnValue(new DOMRect(left, top, width, height));

afterEach(() => {
  setSize(1);
  delete (Element.prototype as { currentCSSZoom?: number }).currentCSSZoom;
});

describe("The size of our controls", () => {
  it("is on the page only while it is not the usual one", () => {
    expect([sizeNow(), document.documentElement.getAttribute("style")]).toEqual([1, null]);
    setSize(1.5);
    expect(sizeNow()).toBe(1.5);
    setSize(1);
    expect([sizeNow(), document.documentElement.style.length]).toEqual([1, 0]);
  });

  it("does not change a box in the control's own pixels", () => {
    setSize(2);
    measured(10, 20, 30, 40); // Chromium before 128
    expect(boxOf(node)).toMatchObject({ left: 10, top: 20, right: 40, bottom: 60, width: 30, height: 40 });
    Object.defineProperty(Element.prototype, "currentCSSZoom", { value: 2, configurable: true });
    measured(20, 40, 60, 80); // and since
    expect(boxOf(node)).toMatchObject({ left: 10, top: 20, right: 40, bottom: 60, width: 30, height: 40 });
  });
});
