<script lang="ts">
  import AqeTooltip from "../../src/lib/AqeTooltip.svelte";
  import AqeTooltipProvider from "../../src/lib/AqeTooltipProvider.svelte";

  const {
    firstContent = "First",
    showFirst = true,
  }: {
    firstContent?: string;
    showFirst?: boolean;
  } = $props();
</script>

<AqeTooltipProvider>
  {#if showFirst}
    <AqeTooltip>
      {#snippet trigger({ props })}
        <button {...props} type="button" data-aqe-tooltip-content={firstContent || undefined}>A</button>
      {/snippet}
    </AqeTooltip>
  {/if}
  <AqeTooltip content="Second">
    {#snippet trigger({ props })}
      <button {...props} type="button">B</button>
    {/snippet}
  </AqeTooltip>
  <AqeTooltip content="Third">
    {#snippet trigger({ props })}
      <button {...props} type="button">C</button>
    {/snippet}
    {#snippet richContent()}
      <img src="data:," alt="Preview" />
    {/snippet}
  </AqeTooltip>
</AqeTooltipProvider>
