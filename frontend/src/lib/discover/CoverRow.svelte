<script lang="ts">
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import { ChevronLeft, ChevronRight } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import CoverTile from './CoverTile.svelte';

	/** A titled row of covers that scrolls sideways (AP-170). Loads itself. */
	let {
		title,
		load,
		empty,
		actions,
		heading = 'h2'
	}: {
		title: string;
		/** Called again whenever it changes (e.g. with another language). */
		load: () => Promise<CatalogHit[]>;
		/** Shown when the row has nothing; without it an empty row is left out. */
		empty?: string;
		actions?: Snippet;
		/** One level lower inside the book sheet, whose title is an h2. */
		heading?: 'h2' | 'h3';
	} = $props();

	let items = $state<CatalogHit[] | null>(null);
	let problem = $state<string | null>(null);
	let scroller = $state<HTMLDivElement | null>(null);

	$effect(() => {
		const loader = load;
		let current = true;
		items = null;
		problem = null;
		loader().then(
			(found) => {
				if (current) items = found;
			},
			(cause: unknown) => {
				if (current) problem = problemOf(cause).message ?? t('error.network');
			}
		);
		return () => {
			current = false;
		};
	});

	function scroll(direction: number): void {
		scroller?.scrollBy({
			left: direction * scroller.clientWidth * 0.8,
			behavior: scrollBehavior()
		});
	}
</script>

{#if items === null || items.length > 0 || problem || empty}
	<section class="grid grid-cols-1 gap-3.5" aria-label={title} data-tour="row">
		<header class="flex items-center justify-between gap-3">
			<svelte:element this={heading} class="title-section">{title}</svelte:element>
			<div class="flex items-center gap-1.5">
				{#if actions}{@render actions()}{/if}
				{#if items && items.length > 3}
					<button
						type="button"
						onclick={() => scroll(-1)}
						class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
						aria-label={t('discover.scrollBack')}
					>
						<ChevronLeft class="size-4" aria-hidden="true" />
					</button>
					<button
						type="button"
						onclick={() => scroll(1)}
						class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
						aria-label={t('discover.scrollOn')}
					>
						<ChevronRight class="size-4" aria-hidden="true" />
					</button>
				{/if}
			</div>
		</header>
		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{:else if items === null}
			<div class="flex gap-4 overflow-hidden" aria-busy="true">
				{#each [0, 1, 2, 3, 4, 5, 6] as index (index)}
					<div class="aspect-square w-36 shrink-0 rounded-md bg-surface-sunken sm:w-42"></div>
				{/each}
				<span class="sr-only">{t('common.loading')}</span>
			</div>
		{:else if items.length === 0}
			<p class="text-sm text-fg-muted">{empty}</p>
		{:else}
			<div
				bind:this={scroller}
				class="-mx-1.5 -mt-1.5 flex snap-x scroll-px-1.5 gap-4 overflow-x-auto px-1.5 pt-1.5 pb-2"
			>
				{#each items as hit (hit.asin)}
					<div class="snap-start">
						<CoverTile {hit} />
					</div>
				{/each}
			</div>
		{/if}
	</section>
{/if}
