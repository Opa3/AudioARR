<script lang="ts">
	import { resolve } from '$app/paths';
	import type { SeriesHit } from '#lib/api/catalog.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Library } from '@lucide/svelte';
	import Cover from './Cover.svelte';
	import WishRefBadge from './WishRefBadge.svelte';

	let { hit }: { hit: SeriesHit } = $props();

	const href = $derived(resolve('/wishes/series/[asin]', { asin: hit.asin }));
	const facts = $derived(
		[
			hit.volumes !== null ? t('catalog.seriesVolumes', { count: hit.volumes }) : null,
			t('catalog.seriesMatches', { count: hit.matches })
		].filter((fact): fact is string => fact !== null)
	);
</script>

<article class="flex gap-3 px-4 py-3">
	<Cover url={hit.cover_url} />
	<div class="grid min-w-0 flex-1 content-start gap-1">
		<h3 class="font-semibold">
			<LanguageBadge language={hit.language} />
			<a {href} class="hover:underline">{hit.name}</a>
		</h3>
		{#if hit.authors.length > 0}
			<p class="text-sm">{hit.authors.join(', ')}</p>
		{/if}
		<p class="text-xs text-fg-muted">{facts.join(' · ')}</p>
	</div>
	<div class="flex shrink-0 flex-col items-end gap-1.5">
		{#if hit.wish}
			<WishRefBadge wish={hit.wish} />
		{/if}
		<a
			{href}
			class="inline-flex items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			<Library class="size-4" aria-hidden="true" />
			{t('catalog.openSeries')}
		</a>
	</div>
</article>
