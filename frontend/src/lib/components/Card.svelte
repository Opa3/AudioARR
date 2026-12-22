<script lang="ts">
	import type { Snippet } from 'svelte';

	/**
	 * A card: a raised surface with a heading, one line below it and the content. The system page
	 * is made of these.
	 */
	let {
		title,
		text,
		id,
		badge,
		actions,
		flush = false,
		children
	}: {
		title: string;
		/** One line under the heading: what the card is for. */
		text?: string;
		/** For a link that jumps to the card (`#id`). */
		id?: string;
		/** Right after the heading: a state. */
		badge?: Snippet;
		/** Controls at the right of the heading; below it on narrow screens. */
		actions?: Snippet;
		/** The content reaches the edges: a list that fills the card. */
		flush?: boolean;
		children: Snippet;
	} = $props();

	const titleId = $props.id();
</script>

<!-- `scroll-mt`: a jump to the card stops below the bar at the top, which stays in place. -->
<section
	{id}
	aria-labelledby={titleId}
	class="min-w-0 scroll-mt-20 rounded-lg border border-border bg-surface-raised"
>
	<header
		class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border px-4 py-3"
	>
		<div class="min-w-0">
			<div class="flex flex-wrap items-center gap-2">
				<h2 id={titleId} class="font-semibold">{title}</h2>
				{#if badge}{@render badge()}{/if}
			</div>
			{#if text}<p class="mt-0.5 text-sm text-fg-muted">{text}</p>{/if}
		</div>
		{#if actions}
			<div class="flex flex-wrap items-center gap-3 text-sm">{@render actions()}</div>
		{/if}
	</header>
	<div class={flush ? 'min-w-0' : 'grid grid-cols-[minmax(0,1fr)] gap-4 px-4 py-4'}>
		{@render children()}
	</div>
</section>
