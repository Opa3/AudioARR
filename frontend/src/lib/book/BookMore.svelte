<script lang="ts">
	import { page } from '$app/state';
	import { can, isAdmin } from '#lib/api/auth.ts';
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import type { BookPage } from '#lib/api/discover.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import CoverRow from '#lib/discover/CoverRow.svelte';
	import { editionFacts, isUpcoming } from '#lib/discover/facts.ts';
	import { authorHref, bookHref, narratorHref, seriesHref } from '#lib/discover/links.ts';
	import SampleButton from '#lib/discover/SampleButton.svelte';
	import SeriesRequestDialog from '#lib/discover/SeriesRequestDialog.svelte';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import ReportProblem from '#lib/reports/ReportProblem.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import NotifyMe from '#lib/wishes/NotifyMe.svelte';
	import FollowSeriesButton from '#lib/watchlist/FollowSeriesButton.svelte';
	import { watching } from '#lib/watchlist/watching.svelte.ts';
	import { ListPlus } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import Adaptations from './Adaptations.svelte';
	import { lengthWords, versionWords } from './facts.ts';
	import type { FactSource } from './question.ts';

	/**
	 * What a book has beyond its stage and its steps, quiet and flat (the prototype leaves it
	 * out): the whole series, following it, the message switch of the own request, "Problem
	 * melden" for a book in the library; from 900px the list of facts; what it is about, its
	 * other readings and similar titles.
	 */
	let {
		data,
		facts,
		own,
		wide,
		heading,
		onownchange,
		onseries
	}: {
		data: BookPage;
		/**
		 * Length, language, version and kind for the list of facts: the book's own, or while a
		 * question is open (and after its yes) what it offers, the same as the pills on the stage.
		 */
		facts: FactSource;
		/**
		 * The person's own request while it is on its way, for "Nachricht, wenn es bereit ist";
		 * null once it is ready or ended, and for someone else's.
		 */
		own: Wish | null;
		/** The page of a book: the list of facts from 900px. */
		wide: boolean;
		heading: 'h2' | 'h3';
		onownchange: (wish: Wish) => void;
		/** A whole series was asked for: the request and the name of the series. */
		onseries: (wish: Wish, name: string) => void;
	} = $props();

	const user = $derived(page.data.auth?.user);
	const admin = $derived(isAdmin(user));
	const mayRequestSeries = $derived(can(user, 'request_series'));

	const book = $derived(data.book);
	/** Series Audible knows: "Ganze Serie anfragen" asks for every missing volume of one. */
	const wholeSeries = $derived(
		book.series.flatMap((one) => (one.asin ? [{ asin: one.asin, name: one.name }] : []))
	);
	const others = $derived(data.editions.filter((edition) => edition.asin !== book.asin));
	const samples = $derived(new Set(data.samples ?? []));
	const upcoming = $derived(isUpcoming(book));
	const released = $derived(
		isUndated(book.release_date)
			? t('discover.book.releaseOpen')
			: book.release_date
				? formatDate(book.release_date, i18n.locale)
				: null
	);
	/** "Nachricht, wenn es bereit ist" belongs to an own request that is still on its way. */
	const notify = $derived(
		own !== null && own.parent_id === null && typeof own.notify_me === 'boolean'
	);

	let longText = $state(false);
	let seriesDialog = $state<SeriesRequestDialog | null>(null);

	function seriesLabel(series: CatalogHit['series'][number]): string {
		return series.position
			? t('edition.seriesVolume', { series: series.name, position: series.position })
			: series.name;
	}

	/** The quiet buttons of the request app, on the ground of the page. */
	const quiet =
		'inline-flex h-button-sm items-center gap-2 rounded-button border border-fg/30 px-4 text-[0.9375rem] font-semibold text-fg hover:border-fg/60';
</script>

{#if (mayRequestSeries && wholeSeries.length > 0) || notify}
	<div class="mt-6 flex flex-wrap items-center gap-2.5">
		{#if mayRequestSeries && wholeSeries.length > 0}
			<!-- Also on a book that is there or asked for: the rest of its series. -->
			<button type="button" onclick={() => seriesDialog?.show()} class={quiet}>
				<ListPlus class="size-4.5" aria-hidden="true" />
				{t('discover.seriesRequest.button')}
			</button>
		{/if}
		{#if watching.canFollow && wholeSeries.length > 0}
			<FollowSeriesButton asin={wholeSeries[0].asin} portal />
		{/if}
		{#if own && notify}
			<NotifyMe wish={own} onchange={onownchange} portal />
		{/if}
	</div>
{/if}

{#if book.owned && book.book_id !== null}
	<!-- Something wrong with the copy in the library (AP-174). -->
	<div class="mt-6">
		{#key book.book_id}<ReportProblem bookId={book.book_id} {admin} portal />{/key}
	</div>
{/if}

{#if wide}
	<!-- From 900px, beside the steps: the facts in a list, as the prototype has them. -->
	<section
		aria-label={t('discover.book.facts')}
		class="mt-8 hidden max-w-[32.5rem] rounded-[0.75rem] border border-border bg-surface-raised px-4.5 py-1 desktop:block"
	>
		<dl class="divide-y divide-border text-sm">
			{#if book.authors.length > 0}{@render row(t('discover.book.author'), authors)}{/if}
			{#if book.narrators.length > 0}
				{@render row(t('discover.narrator.label'), narrators)}
			{/if}
			{#if facts.runtime_minutes}
				{@render row(t('discover.book.runtime'), null, lengthWords(facts.runtime_minutes, t))}
			{/if}
			{#if facts.language}
				{@render row(t('discover.book.language'), null, t(`settings.language.${facts.language}`))}
			{/if}
			{#if facts.abridged !== null}
				{@render row(t('discover.book.version'), null, versionWords(facts.abridged, t))}
			{/if}
			{#if facts.kind === 'audio_drama'}
				{@render row(t('discover.book.kind'), null, t('edition.kind.audioDrama'))}
			{/if}
			{#if book.series.length > 0}{@render row(t('discover.book.series'), seriesLinks)}{/if}
			{#if released}
				{@render row(
					t(upcoming ? 'discover.book.releasesLabel' : 'discover.book.releasedLabel'),
					null,
					released
				)}
			{/if}
			{#if data.publisher}
				{@render row(t('discover.book.publisher'), null, data.publisher)}
			{/if}
		</dl>
	</section>
{/if}

{#if data.description}
	<section class="mt-9 grid justify-items-start gap-3">
		<svelte:element this={heading} class="title-section">{t('discover.book.about')}</svelte:element>
		<p
			class={[
				'max-w-prose text-[0.96875rem] leading-relaxed whitespace-pre-line text-fg/85',
				!longText && 'line-clamp-6'
			]}
		>
			{data.description}
		</p>
		{#if data.description.length > 400}
			<button
				type="button"
				onclick={() => (longText = !longText)}
				aria-expanded={longText}
				class="min-h-11 text-sm link"
			>
				{t(longText ? 'discover.book.less' : 'discover.book.more')}
			</button>
		{/if}
	</section>
{/if}

{#key book.asin}<Adaptations asin={book.asin} {heading} />{/key}

{#if others.length > 0}
	<section class="mt-9 grid gap-3">
		<div class="grid gap-1">
			<svelte:element this={heading} class="title-section">
				{t('discover.book.editions')}
			</svelte:element>
			<p class="max-w-prose text-sm text-fg-muted">{t('discover.book.editionsHelp')}</p>
		</div>
		<!-- Each reading is a book of its own: it opens there, and is asked for there. -->
		<ul class="divide-y divide-border rounded-panel border border-border bg-surface-raised">
			{#each others as edition (edition.asin)}
				{@const line = editionFacts(edition)}
				<li class="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
					<Cover url={edition.cover_url} />
					<div class="grid min-w-0 flex-1 basis-40 gap-0.5 text-sm wrap-anywhere">
						<a href={bookHref(edition.asin)} class="font-semibold hover:underline">
							{edition.title}
						</a>
						{#if edition.narrators.length > 0}
							<p class="text-fg-muted">
								{t('edition.narratedBy', { names: edition.narrators.join(', ') })}
							</p>
						{/if}
						{#if line.length > 0}
							<p class="text-xs text-fg-muted first-letter:uppercase">{line.join(' · ')}</p>
						{/if}
					</div>
					{#if samples.has(edition.asin)}
						<div class="ml-auto shrink-0">
							<SampleButton asin={edition.asin} title={edition.title} />
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	</section>
{/if}

{#if data.similar.length > 0}
	{@const similar = data.similar}
	<div class="mt-9">
		<CoverRow title={t('discover.book.similar')} load={() => Promise.resolve(similar)} {heading} />
	</div>
{/if}

{#if mayRequestSeries && wholeSeries.length > 0}
	<SeriesRequestDialog
		bind:this={seriesDialog}
		series={wholeSeries}
		language={book.language}
		onrequested={onseries}
	/>
{/if}

{#snippet row(label: string, value: Snippet | null, text?: string | null)}
	<div class="flex min-h-11 items-center justify-between gap-4 py-2.75">
		<dt class="shrink-0 text-fg-muted">{label}</dt>
		<dd class="min-w-0 text-right font-bold first-letter:uppercase">
			{#if value}{@render value()}{:else}{text}{/if}
		</dd>
	</div>
{/snippet}

{#snippet authors()}
	{#each book.authors as author, index (author)}{index > 0 ? ', ' : ''}<a
			href={authorHref(author, book.language)}
			class="link">{author}</a
		>{/each}
{/snippet}

{#snippet narrators()}
	{#each book.narrators as narrator, index (narrator)}{index > 0 ? ', ' : ''}<a
			href={narratorHref(narrator, book.language)}
			class="link">{narrator}</a
		>{/each}
{/snippet}

{#snippet seriesLinks()}
	{#each book.series as series, index (series.asin ?? series.name)}{index > 0
			? ', '
			: ''}{#if series.asin}<a href={seriesHref(series.asin, book.language)} class="link"
				>{seriesLabel(series)}</a
			>{:else}{seriesLabel(series)}{/if}{/each}
{/snippet}
