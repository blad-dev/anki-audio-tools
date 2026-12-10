<script lang="ts">
  import { Tooltip } from "bits-ui";
  import type { Snippet } from "svelte";

  import { provideSharedTooltip, type TooltipTrigger } from "./shared-tooltip.js";

  const { children }: { children?: Snippet } = $props();

  const contentId = $props.id();
  // None or one. As a list, the closing tooltip can still read its trigger.
  let openTriggers = $state.raw<readonly TooltipTrigger[]>([]);

  provideSharedTooltip({
    contentId,
    close(trigger) {
      if (openTriggers.includes(trigger)) closeTooltip();
    },
    isOpenFor: (trigger) => openTriggers.includes(trigger),
    open(trigger) {
      openTriggers = [trigger];
    },
  });

  function closeTooltip(): void {
    openTriggers = [];
  }
</script>

<svelte:window onscroll={closeTooltip} />

{@render children?.()}

{#each openTriggers as trigger (trigger)}
  <Tooltip.Provider delayDuration={0} disableHoverableContent={true} skipDelayDuration={0}>
    <Tooltip.Root open onOpenChange={closeTooltip}>
      <Tooltip.Portal>
        <Tooltip.Content
          id={contentId}
          align={trigger.align}
          class={trigger.richContent
            ? "aqe-ui-root aqe-rich-tooltip aqe-rich-tooltip-with-media"
            : "aqe-ui-root aqe-rich-tooltip"}
          collisionPadding={8}
          customAnchor={trigger.element}
          side={trigger.side}
          sideOffset={trigger.sideOffset}
        >
          {#if trigger.richContent}
            {@render trigger.richContent()}
          {:else}
            {trigger.content}
          {/if}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  </Tooltip.Provider>
{/each}

<style>
  :global(.aqe-rich-tooltip),
  :global(.aqe-ui-root.aqe-rich-tooltip) {
    background: color-mix(in srgb, var(--canvas-elevated, Canvas) 94%, var(--canvas, Canvas));
    border: 1px solid color-mix(in srgb, var(--border, ButtonBorder) 84%, transparent);
    border-radius: 8px;
    box-shadow:
      0 10px 24px rgb(0 0 0 / 18%),
      0 1px 0 rgb(255 255 255 / 14%) inset;
    color: var(--fg, CanvasText);
    font: 11px/1.35 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    letter-spacing: normal;
    margin: 0;
    max-width: min(32ch, calc(100vw - 24px));
    padding: 6px 8px;
    pointer-events: none;
    text-align: left;
    text-shadow: none;
    text-transform: none;
    white-space: pre-line;
    z-index: 2147483647;
  }

  :global(.aqe-rich-tooltip-with-media),
  :global(.aqe-ui-root.aqe-rich-tooltip-with-media) {
    max-width: min(360px, calc(100vw - 24px));
    padding: 8px;
    white-space: normal;
  }

  :global(.aqe-rich-tooltip[data-starting-style]) {
    opacity: 0;
    transform: translateY(2px) scale(0.98);
  }

  :global(.aqe-rich-tooltip[data-ending-style]) {
    opacity: 0;
    transform: translateY(1px) scale(0.99);
  }
</style>
