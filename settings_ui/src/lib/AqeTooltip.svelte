<script lang="ts">
  import type { Snippet } from "svelte";
  import { createAttachmentKey } from "svelte/attachments";

  import { TOOLTIP_CONTENT_ATTRIBUTE } from "./rich-tooltip.js";
  import {
    useSharedTooltip,
    type TooltipAlign,
    type TooltipSide,
    type TooltipTrigger,
  } from "./shared-tooltip.js";

  const {
    align = "center",
    content,
    disabled = false,
    richContent,
    side = "top",
    sideOffset = 8,
    trigger,
  }: {
    align?: TooltipAlign;
    content?: string;
    disabled?: boolean;
    richContent?: Snippet;
    side?: TooltipSide;
    sideOffset?: number;
    trigger: Snippet<[{ props: Record<string, unknown> }]>;
  } = $props();

  const tooltip = useSharedTooltip();
  const attachmentKey = createAttachmentKey();
  let element: HTMLElement | null = null;
  let observedContent = $state("");
  let isHovered = false;
  let isPressed = false;

  const resolvedContent = $derived((content ?? observedContent).trim());
  const isDisabled = $derived(disabled || (resolvedContent.length === 0 && !richContent));

  const self: TooltipTrigger = {
    get align() { return align; },
    get content() { return resolvedContent; },
    get element() { return element; },
    get richContent() { return richContent; },
    get side() { return side; },
    get sideOffset() { return sideOffset; },
  };

  $effect(() => {
    if (isDisabled) tooltip.close(self);
  });

  function attach(node: HTMLElement): () => void {
    const syncObservedContent = (): void => {
      observedContent = node.getAttribute(TOOLTIP_CONTENT_ATTRIBUTE) ?? "";
    };
    element = node;
    syncObservedContent();
    const observer = new MutationObserver(syncObservedContent);
    observer.observe(node, { attributeFilter: [TOOLTIP_CONTENT_ATTRIBUTE] });
    return () => {
      observer.disconnect();
      tooltip.close(self);
      element = null;
    };
  }

  function handlePointerMove(event: PointerEvent): void {
    // Only entering opens the tooltip, so it stays closed after a click or Escape.
    if (isDisabled || isHovered || event.pointerType === "touch") return;
    isHovered = true;
    tooltip.open(self);
  }

  function handlePointerLeave(): void {
    isHovered = false;
    tooltip.close(self);
  }

  function handlePointerDown(): void {
    isPressed = true;
    document.addEventListener("pointerup", handlePointerUp, { once: true });
  }

  function handlePointerUp(): void {
    isPressed = false;
  }

  function handleFocus(): void {
    if (isDisabled || isPressed) return;
    tooltip.open(self);
  }

  function close(): void {
    tooltip.close(self);
  }

  const triggerProps = $derived({
    [attachmentKey]: attach,
    "aria-describedby": tooltip.isOpenFor(self) ? tooltip.contentId : undefined,
    tabindex: isDisabled ? undefined : 0,
    onblur: close,
    onclick: close,
    onfocus: handleFocus,
    onpointerdown: handlePointerDown,
    onpointerleave: handlePointerLeave,
    onpointermove: handlePointerMove,
    onpointerup: handlePointerUp,
  });
</script>

{@render trigger({ props: triggerProps })}
