import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";

import SettingsDisabledTooltipHarness from "./fixtures/SettingsDisabledTooltipHarness.svelte";

describe("AqeTooltip", () => {
  it("creates its content the first time it opens and can open again", async () => {
    render(SettingsDisabledTooltipHarness, { props: { variant: "choice-group" } });
    const target = screen.getByTestId("choice-a").closest<HTMLElement>(".field-tooltip-target")!;

    expect(openTooltip()).toBeNull();

    for (let repeat = 0; repeat < 2; repeat += 1) {
      await fireEvent.pointerMove(target, { pointerType: "mouse" });
      await waitFor(() => expect(openTooltip()).toHaveTextContent("Does the thing."));
      await fireEvent.keyDown(document, { key: "Escape" });
      await waitFor(() => expect(openTooltip()).toBeNull());
      await fireEvent.pointerLeave(target, { pointerType: "mouse" });
    }
  });
});

function openTooltip(): HTMLElement | null {
  return document.querySelector<HTMLElement>(".aqe-rich-tooltip");
}
