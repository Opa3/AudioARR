<script lang="ts">
	import { releaseNotes, type Inline } from './notes.ts';

	/**
	 * The notes of a release, drawn from Markdown with the page's own elements (see `notes.ts`):
	 * never as HTML.
	 */
	let { markdown }: { markdown: string } = $props();

	const blocks = $derived(releaseNotes(markdown));
</script>

{#snippet inlines(parts: Inline[])}
	{#each parts as part, index (index)}
		{#if part.kind === 'text'}
			{part.text}
		{:else if part.kind === 'bold'}
			<strong class="font-semibold">{@render inlines(part.children)}</strong>
		{:else if part.kind === 'italic'}
			<em>{@render inlines(part.children)}</em>
		{:else if part.kind === 'code'}
			<code class="rounded bg-surface-sunken px-1 py-0.5 font-mono text-[0.8125rem]"
				>{part.text}</code
			>
		{:else}
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- an address of GitHub -->
			<a href={part.href} class="link" target="_blank" rel="noopener noreferrer"
				>{@render inlines(part.children)}</a
			>
		{/if}
	{/each}
{/snippet}

<div class="grid gap-2 text-sm leading-relaxed [overflow-wrap:anywhere]">
	{#each blocks as block, index (index)}
		{#if block.kind === 'heading'}
			<h4 class="mt-1 font-semibold">{@render inlines(block.children)}</h4>
		{:else if block.kind === 'paragraph'}
			<p>{@render inlines(block.children)}</p>
		{:else if block.ordered}
			<ol class="grid list-decimal gap-1 pl-5">
				{#each block.items as item, itemIndex (itemIndex)}
					<li>{@render inlines(item)}</li>
				{/each}
			</ol>
		{:else}
			<ul class="grid list-disc gap-1 pl-5">
				{#each block.items as item, itemIndex (itemIndex)}
					<li>{@render inlines(item)}</li>
				{/each}
			</ul>
		{/if}
	{/each}
</div>
