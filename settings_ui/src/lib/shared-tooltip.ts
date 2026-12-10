import { getContext, setContext, type Snippet } from "svelte";

export type TooltipAlign = "start" | "center" | "end";
export type TooltipSide = "top" | "bottom" | "left" | "right";

/** An element that shows the shared tooltip while it is hovered or focused. */
export interface TooltipTrigger {
  readonly align: TooltipAlign;
  readonly content: string;
  readonly element: HTMLElement | null;
  readonly richContent: Snippet | undefined;
  readonly side: TooltipSide;
  readonly sideOffset: number;
}

/**
 * The one tooltip of an AqeTooltipProvider.
 *
 * A toolbar has dozens of triggers but shows one tooltip at a time, so the
 * triggers stay plain elements and the tooltip exists only while it is open.
 */
export interface SharedTooltip {
  readonly contentId: string;
  close(trigger: TooltipTrigger): void;
  isOpenFor(trigger: TooltipTrigger): boolean;
  open(trigger: TooltipTrigger): void;
}

const SHARED_TOOLTIP = Symbol("AQE shared tooltip");

export function provideSharedTooltip(tooltip: SharedTooltip): void {
  setContext(SHARED_TOOLTIP, tooltip);
}

export function useSharedTooltip(): SharedTooltip {
  const tooltip = getContext<SharedTooltip | undefined>(SHARED_TOOLTIP);
  if (!tooltip) throw new Error("AqeTooltip needs an AqeTooltipProvider.");
  return tooltip;
}
