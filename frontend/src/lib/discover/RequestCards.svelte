<script lang="ts">
	import { resolve } from '$app/paths';
	import type { DiscoverHit } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { isLocked } from '#lib/book/unlocking.svelte.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { barFraction } from '#lib/wishes/progress.ts';
	import { ChevronLeft, ChevronRight } from '@lucide/svelte';
	import { bookHref } from './links.ts';
	import { coverTint } from './tint.ts';

	/**
	 * The row of the latest requests (docs/entdecken.md): wide cards instead of covers, each on a
	 * ground in the colour of its cover, with how far the request is. Loads itself.
	 */
	let {
		title,
		load
	}: {
		title: string;
		/** Called again whenever it changes (e.g. with another language). */
		load: () => Promise<DiscoverHit[]>;
	} = $props();

	let items = $state<DiscoverHit[] | null>(null);
	let problem = $state<string | null>(null);
	let tints = $state<Record<string, string>>({});
	let scroller = $state<HTMLDivElement | null>(null);

	$effect(() => {
		const loader = load;
		let current = true;
		items = null;
		problem = null;
		loader().then(
			(found) => {
				if (!current) return;
				items = found;
				for (const hit of found) {
					void coverTint(hit.cover_url).then((tint) => {
						if (current && tint) tints[hit.asin] = tint;
					});
				}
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

	function fraction(hit: DiscoverHit): number | null {
		return hit.wish && hit.progress ? barFraction(hit.progress) : null;
	}
</script>

{#if items === null || items.length > 0 || problem}
	<section class="grid grid-cols-1 gap-3.5" aria-label={title} data-tour="row">
		<header class="flex items-center justify-between gap-3">
			<h2 class="title-section">{title}</h2>
			<div class="flex items-center gap-1.5">
				<a
					href={resolve('/app/mine')}
					class="mr-1.5 text-sm font-semibold text-fg-muted hover:text-fg hover:underline"
				>
					{t('discover.seeAll')}
				</a>
				{#if items && items.length > 2}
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
				{#each [0, 1, 2] as index (index)}
					<div class="h-28 w-72 shrink-0 rounded-lg bg-surface-sunken md:h-37 md:w-100"></div>
				{/each}
				<span class="sr-only">{t('common.loading')}</span>
			</div>
		{:else}
			<div
				bind:this={scroller}
				class="-mx-1 flex snap-x scroll-px-1 gap-2.5 overflow-x-auto px-1 pb-2 md:gap-4"
			>
				{#each items as hit (hit.asin)}
					{@const shown = portalState(
						{
							owned: hit.owned,
							status: hit.wish?.status ?? null,
							progress: hit.progress,
							releaseDate: hit.release_date,
							locked: isLocked(hit),
							asksYou: wishAsks(hit.wish)
						},
						i18n.locale
					)}
					{@const done = fraction(hit)}
					<a
						href={bookHref(hit.asin)}
						class="on-cover relative flex h-28 w-72 shrink-0 snap-start gap-3 overflow-hidden rounded-lg bg-stage p-3 text-scrim-fg md:h-37 md:w-100 md:gap-3.5 md:p-4"
						style:background-color={tints[hit.asin]}
					>
						<span class="flex min-w-0 flex-1 flex-col items-start">
							{#if hit.authors.length > 0}
								<span class="w-full truncate text-[0.8125rem] font-medium text-scrim-fg/80">
									{hit.authors.join(', ')}
								</span>
							{/if}
							<span
								class="mt-px line-clamp-2 text-base leading-tight font-bold tracking-[-0.015em] md:text-[1.09375rem]"
							>
								{hit.title}
							</span>
							{#if shown}<StateWord standing={shown} class="mt-auto pt-1.5" />{/if}
						</span>
						{#if hit.cover_url}
							<img
								src={hit.cover_url}
								alt=""
								loading="lazy"
								referrerpolicy="no-referrer"
								class="size-22 shrink-0 self-center rounded-sm object-cover md:size-28"
							/>
						{/if}
						{#if done !== null}
							<span class="absolute inset-x-0 bottom-0 h-[3px] bg-scrim-ink/30" aria-hidden="true">
								<span
									class="block h-full bg-scrim-fg"
									style:width={`${Math.round(Math.min(1, Math.max(0, done)) * 100)}%`}
								></span>
							</span>
						{/if}
					</a>
				{/each}
			</div>
		{/if}
	</section>
{/if}
