<script lang="ts">
	import { resolve } from '$app/paths';
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import { durationParts } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Check, Plus } from '@lucide/svelte';
	import Cover from './Cover.svelte';
	import WishRefBadge from './WishRefBadge.svelte';
	import { kindLabel } from './labels';

	let {
		hit,
		busy = false,
		problem = null,
		onwish,
		position = null,
		seriesLinks = true
	}: {
		hit: CatalogHit;
		busy?: boolean;
		problem?: string | null;
		/** `pin`: only this edition fulfils the wish. */
		onwish: (pin: boolean) => void;
		/** Volume number when shown in a series. */
		position?: string | null;
		seriesLinks?: boolean;
	} = $props();

	const runtime = $derived(
		hit.runtime_minutes
			? durationParts(hit.runtime_minutes * 60)
					.map((part) => t(part.key, { count: part.count }))
					.join(' ')
			: null
	);
	const year = $derived(hit.release_date ? hit.release_date.slice(0, 4) : null);
	const facts = $derived(
		[
			hit.kind ? t(kindLabel[hit.kind]) : null,
			hit.abridged === true
				? t('edition.abridged')
				: hit.abridged === false
					? t('edition.unabridged')
					: null,
			runtime,
			year
		].filter((fact): fact is string => fact !== null)
	);
</script>

<article class="flex gap-3 px-4 py-3">
	<Cover url={hit.cover_url} />
	<div class="grid min-w-0 flex-1 content-start gap-1">
		<h3 class="font-semibold">
			<LanguageBadge language={hit.language} />
			{#if position}<span class="text-fg-muted">{position}.</span>{/if}
			{hit.title}
			{#if hit.subtitle}<span class="font-normal text-fg-muted">: {hit.subtitle}</span>{/if}
		</h3>
		{#if hit.authors.length > 0}
			<p class="text-sm">{hit.authors.join(', ')}</p>
		{/if}
		{#if hit.narrators.length > 0}
			<p class="text-sm text-fg-muted">
				{t('edition.narratedBy', { names: hit.narrators.join(', ') })}
			</p>
		{/if}
		{#if seriesLinks && hit.series.length > 0}
			<p class="flex flex-wrap gap-x-3 text-sm">
				{#each hit.series as series (series.asin ?? series.name)}
					{#if series.asin}
						<a href={resolve('/wishes/series/[asin]', { asin: series.asin })} class="link">
							{series.position
								? t('edition.seriesVolume', { series: series.name, position: series.position })
								: series.name}
						</a>
					{:else}
						<span class="text-fg-muted">{series.name}</span>
					{/if}
				{/each}
			</p>
		{/if}
		{#if facts.length > 0}
			<p class="text-xs text-fg-muted">{facts.join(' · ')}</p>
		{/if}
		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</div>
	<div class="flex shrink-0 flex-col items-end gap-1.5">
		{#if hit.owned}
			<span class="inline-flex items-center gap-1 text-sm text-ok">
				<Check class="size-4" aria-hidden="true" />
				{t('catalog.owned')}
			</span>
			{#if hit.library_url}<LibraryLink href={hit.library_url} />{/if}
		{:else if hit.wish}
			<WishRefBadge wish={hit.wish} />
		{:else}
			<button
				type="button"
				onclick={() => onwish(false)}
				disabled={busy}
				class="inline-flex items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				<Plus class="size-4" aria-hidden="true" />
				{t('catalog.wish')}
			</button>
			<button
				type="button"
				onclick={() => onwish(true)}
				disabled={busy}
				title={t('catalog.wishThisEditionHelp')}
				class="rounded-md px-2 py-1 text-xs text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
			>
				{t('catalog.wishThisEdition')}
			</button>
		{/if}
	</div>
</article>
