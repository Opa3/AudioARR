<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import {
		getGaps,
		requestMissing,
		type GapSeries,
		type GapVolume,
		type LibraryGaps
	} from '#lib/api/gaps.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import { seriesRequested } from '#lib/book/requesting.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { BookCheck } from '@lucide/svelte';
	import GapSeriesCard from './GapSeriesCard.svelte';
	import { orderSeries } from './gaps';

	/**
	 * The series of the library that are not complete, the ones with the least missing first
	 * (docs/bibliothek.md). Asking goes through the wishes: a whole series with one click, or
	 * a single volume. The page of the request app and the view of the admin library share it.
	 * The request app asks for a series undoably, with "Rückgängig" in the toast; its single
	 * volumes are asked for on their book. The admin area asks at once, as always.
	 */
	let {
		area,
		language = null,
		version = 0
	}: {
		area: 'app' | 'admin';
		/** Only series in this language. */
		language?: Language | null;
		/** Changes when the library was read again. */
		version?: number;
	} = $props();

	let gaps = $state<LibraryGaps | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state<string | null>(null);
	let problems = $state<Record<string, string>>({});

	// The order is set when the page loads and kept while someone works on it: a series whose
	// volumes were just requested stays where it is instead of jumping to the end.
	let order = $state<number[]>([]);
	let underway = $state<Set<number>>(new Set());

	async function load(fresh: boolean): Promise<void> {
		const wanted = language;
		try {
			const found = await getGaps(wanted);
			if (wanted !== language) return;
			const sorted = orderSeries(found.series).map((series) => series.series_id);
			if (fresh) {
				order = sorted;
				underway = new Set(
					found.series.filter((series) => series.missing === 0).map((series) => series.series_id)
				);
			} else {
				const known = new Set(order);
				order = [...order, ...sorted.filter((id) => !known.has(id))];
			}
			gaps = found;
			problem = null;
		} catch (cause) {
			if (fresh || gaps === null) problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void language;
		void version;
		gaps = null;
		void load(true);
	});

	// Requests move on by themselves (approved, found, imported): the cards follow.
	$effect(() => reloadOnLive(() => void load(false), { kinds: ['wish.', 'import.', 'library.'] }));

	const shown = $derived.by((): GapSeries[] => {
		if (!gaps) return [];
		const byId = new Map(gaps.series.map((series) => [series.series_id, series]));
		return order.flatMap((id) => byId.get(id) ?? []);
	});
	const incomplete = $derived(shown.filter((series) => !underway.has(series.series_id)));
	const requested = $derived(shown.filter((series) => underway.has(series.series_id)));

	async function run(key: string, request: () => Promise<unknown>): Promise<void> {
		busy = key;
		delete problems[key];
		try {
			await request();
			await load(false);
		} catch (cause) {
			problems[key] = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
		}
	}

	function requestSeries(series: GapSeries, key: string, skip: string[]): void {
		if (area === 'admin') {
			void run(key, () => requestMissing(series.series_id, skip));
			return;
		}
		// The request app asks undoably: the toast "Angefragt" offers "Rückgängig", as on a book.
		void run(key, async () => {
			const wish = await requestMissing(series.series_id, skip, true);
			seriesRequested({ wish, name: series.name, onundo: () => void load(false) });
		});
	}

	function requestVolume(_series: GapSeries, volume: GapVolume, key: string): void {
		void run(key, () => createWish({ book_id: volume.book_id }));
	}

	const legend = $derived([
		{ label: t('gaps.state.owned'), place: 'bg-surface-hover' },
		{
			label: t(area === 'admin' ? 'gaps.state.wished' : 'gaps.state.requested'),
			place: 'border border-info'
		},
		{ label: t('gaps.state.hole'), place: 'border border-dashed border-fg' },
		{ label: t('gaps.legend.later'), place: 'border border-dashed border-border-strong' }
	]);
</script>

{#if problem}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{problem}</p>
		<button
			type="button"
			onclick={() => load(true)}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if gaps === null}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<div class="grid gap-4">
		{#if shown.length === 0}
			<div
				class="grid justify-items-center gap-2 rounded-lg border border-dashed border-border bg-surface-raised px-6 py-14 text-center text-fg-muted"
			>
				<BookCheck class="size-10" aria-hidden="true" />
				<p class="max-w-md text-fg">{t('gaps.empty')}</p>
			</div>
		{:else}
			<div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 text-sm">
				<p class="text-fg-muted">
					{t('gaps.summary', {
						series: gaps.series.filter((series) => series.missing > 0).length,
						missing: gaps.missing,
						holes: gaps.holes
					})}
				</p>
				<ul class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted" aria-hidden="true">
					{#each legend as entry (entry.label)}
						<li class="flex items-center gap-1.5">
							<span class={['size-3.5 rounded-[4px]', entry.place]}></span>
							{entry.label}
						</li>
					{/each}
				</ul>
			</div>

			{#if incomplete.length > 0}
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each incomplete as series (series.series_id)}
						<GapSeriesCard
							{series}
							{area}
							{busy}
							{problems}
							onseries={requestSeries}
							onvolume={requestVolume}
						/>
					{/each}
				</ul>
			{/if}

			{#if requested.length > 0}
				<section class="grid gap-3" aria-labelledby="gaps-requested">
					<h2 id="gaps-requested" class="title-section">
						{t(area === 'admin' ? 'gaps.wishedTitle' : 'gaps.requestedTitle')}
					</h2>
					<ul
						class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
					>
						{#each requested as series (series.series_id)}
							<GapSeriesCard
								{series}
								{area}
								{busy}
								{problems}
								onseries={requestSeries}
								onvolume={requestVolume}
							/>
						{/each}
					</ul>
				</section>
			{/if}
		{/if}

		{#if gaps.unchecked > 0}
			<p class="text-sm text-fg-muted">{t('gaps.uncheckedSeries', { count: gaps.unchecked })}</p>
		{/if}
	</div>
{/if}
