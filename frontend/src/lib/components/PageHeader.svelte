<script lang="ts">
	import { page } from '$app/state';
	import { appAllows } from '#lib/api/auth.ts';
	import type { Snippet } from 'svelte';

	let {
		title,
		note,
		badge,
		actions
	}: {
		title: string;
		/** One quiet line under the title: what the page holds right now. */
		note?: string;
		/** Shown right after the title, e.g. the language. */
		badge?: Snippet;
		actions?: Snippet;
	} = $props();

	// Page titles are set like a book (Newsreader), the request app's larger than the admin area's.
	const app = $derived(appAllows(page.url.pathname));
</script>

<header class="mb-6 flex flex-wrap items-end justify-between gap-x-3 gap-y-4">
	<div class="min-w-0">
		<h1 class={['flex flex-wrap items-center gap-x-3 gap-y-1', app ? 'title-page' : 'title-admin']}>
			{title}
			{#if badge}
				<!-- Badges are not titles: they keep the face of the text, not Newsreader. -->
				<span class="inline-flex items-center font-sans tracking-normal">{@render badge()}</span>
			{/if}
		</h1>
		{#if note}<p class="mt-1 text-fg-muted">{note}</p>{/if}
	</div>
	{#if actions}
		<div class="flex items-center gap-2">{@render actions()}</div>
	{/if}
</header>
