import { fireEvent, render, screen } from "@testing-library/svelte";
import { tick } from "svelte";
import { describe, expect, it } from "vitest";

import AqeTooltipHarness from "./fixtures/AqeTooltipHarness.svelte";

describe("AqeTooltip", () => {
  it("shares one tooltip between its triggers", async () => {
    render(AqeTooltipHarness);
    expect(tooltipTexts()).toEqual([]);

    await hover(button("A"));
    expect(tooltipTexts()).toEqual(["First"]);
    expect(button("A")).toHaveAccessibleDescription("First");

    await leave(button("A"));
    expect(tooltipTexts()).toEqual([]);

    await hover(button("B"));
    expect(tooltipTexts()).toEqual(["Second"]);
    expect(button("A")).not.toHaveAttribute("aria-describedby");
    expect(button("B")).toHaveAccessibleDescription("Second");
  });

  it("moves from a focused trigger to a hovered one", async () => {
    render(AqeTooltipHarness);

    await focus(button("A"));
    expect(tooltipTexts()).toEqual(["First"]);

    await hover(button("B"));
    expect(tooltipTexts()).toEqual(["Second"]);

    await fireEvent.blur(button("A"));
    expect(tooltipTexts()).toEqual(["Second"]);
  });

  it("shows rich content in place of the text", async () => {
    render(AqeTooltipHarness);

    await hover(button("C"));

    expect(screen.getByAltText("Preview").closest(".aqe-rich-tooltip")).toHaveClass("aqe-rich-tooltip-with-media");
    expect(tooltipTexts()).toEqual([""]);
  });

  it("stays closed after a click until the pointer returns", async () => {
    render(AqeTooltipHarness);
    await hover(button("A"));

    await fireEvent.pointerDown(button("A"));
    await focus(button("A"));
    await fireEvent.pointerUp(button("A"));
    await fireEvent.click(button("A"));
    await hover(button("A"));
    expect(tooltipTexts()).toEqual([]);

    await leave(button("A"));
    await hover(button("A"));
    expect(tooltipTexts()).toEqual(["First"]);
  });

  it.each([
    ["Escape", () => fireEvent.keyDown(document, { key: "Escape" })],
    ["scrolling", () => fireEvent(document, new Event("scroll", { bubbles: true }))],
    ["losing the focus", () => fireEvent.blur(button("A"))],
  ])("closes on %s", async (_name, close) => {
    render(AqeTooltipHarness);
    await focus(button("A"));
    expect(tooltipTexts()).toEqual(["First"]);

    await close();

    expect(tooltipTexts()).toEqual([]);
  });

  it("ignores touch", async () => {
    render(AqeTooltipHarness);

    await fireEvent(button("A"), pointerEvent("pointermove", "touch"));

    expect(tooltipTexts()).toEqual([]);
  });

  it("follows the text of its trigger and closes without one", async () => {
    const { rerender } = render(AqeTooltipHarness);
    await hover(button("A"));

    await rerender({ firstContent: "Changed" });
    await tick();
    expect(tooltipTexts()).toEqual(["Changed"]);

    await rerender({ firstContent: "" });
    await tick();
    expect(tooltipTexts()).toEqual([]);
    expect(button("A")).not.toHaveAttribute("tabindex");

    await leave(button("A"));
    await rerender({ firstContent: "Back" });
    await tick();
    await hover(button("A"));
    expect(tooltipTexts()).toEqual(["Back"]);
    expect(button("A")).toHaveAttribute("tabindex", "0");
  });

  it("closes when its trigger disappears", async () => {
    const { rerender } = render(AqeTooltipHarness);
    await hover(button("A"));

    await rerender({ showFirst: false });
    expect(tooltipTexts()).toEqual([]);

    await rerender({ showFirst: true });
    await hover(button("A"));
    expect(tooltipTexts()).toEqual(["First"]);
  });
});

function button(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

function tooltipTexts(): string[] {
  return Array.from(document.querySelectorAll(".aqe-rich-tooltip")).map((tooltip) => tooltip.textContent!.trim());
}

async function hover(target: HTMLElement): Promise<void> {
  await fireEvent(target, pointerEvent("pointermove", "mouse"));
}

async function leave(target: HTMLElement): Promise<void> {
  await fireEvent(target, pointerEvent("pointerleave", "mouse"));
}

async function focus(target: HTMLElement): Promise<void> {
  target.focus();
  await tick();
}

/** jsdom has no PointerEvent, and fireEvent drops the pointer type. */
function pointerEvent(type: string, pointerType: string): Event {
  return Object.assign(new MouseEvent(type, { bubbles: type === "pointermove" }), { pointerType });
}
