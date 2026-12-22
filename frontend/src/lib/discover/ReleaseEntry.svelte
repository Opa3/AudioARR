<script lang="ts">
	import type { CalendarHit, CalendarReason } from '#lib/api/discover.ts';
	import { sameWish, wishOf } from '#lib/book/known.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { watching } from '#lib/watchlist/watching.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import { shownReasons } from './calendar.ts';
	import { authorHref, bookHref, seriesHref } from './links.ts';

	/**
	 * One book of the release calendar (docs/entdecken.md#kalender): what it is, why it is
	 * listed, and what happens on its release day. Cover and title open the book, where it is
	 * asked for or saved.
	 */
	let {
		hit,
		today
	}: {
		hit: CalendarHit;
		/** The day the calendar starts with, YYYY-MM-DD. */
		today: string;
	} = $props();

	const announced = $derived(hit.release_date > today);
	const series = $derived(hit.series[0] ?? null);
	const watched = $derived(watching.items[hit.asin] !== undefined);
	/** A series of the book is followed: its release day asks for it (`core/watchlist.py`). */
	const followed = $derived(
		hit.series.some((series) => series.asin !== null && watching.series[series.asin] !== undefined)
	);
	/** What this tab learnt about a request for the book goes before what the calendar loaded. */
	const wish = $derived(wishOf(hit));

	/**
	 * Where the request for the book stands, in the words of the portal and as on its cover: an
	 * announced book that is asked for "Erscheint am …".
	 */
	const standing = $derived(
		wish
			? portalState(
					{
						status: wish.status,
						progress: sameWish(wish, hit.wish) ? hit.progress : null,
						releaseDate: hit.release_date,
						asksYou: wishAsks(wish)
					},
					i18n.locale
				)
			: null
	);

	/** What AudioARR does on the release day, in one sentence. */
	const note = $derived.by(() => {
		if (!announced) return null;
		if (wish) {
			return wish.status === 'awaiting_approval'
				? t('releases.note.awaitingApproval')
				: t('releases.note.requested');
		}
		// Only kept in mind ("Für später merken"): nothing to promise for the release day.
		if (watched) return t(followed ? 'releases.note.watched' : 'portal.savedNote');
		return hit.monitored ? t('releases.note.monitored') : null;
	});

	function reasonText(reason: CalendarReason): string {
		if (reason === 'narrator') {
			return t('releases.reason.narrator', { name: hit.narrator ?? hit.narrators[0] ?? '' });
		}
		return t(`releases.reason.${reason as 'series' | 'author' | 'bestseller'}`);
	}
	const reasons = $derived(shownReasons(hit).map(reasonText));
</script>

<li data-book-card class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3.5 gap-y-2.5 px-4 py-3.5">
	<a href={bookHref(hit.asin)} tabindex="-1" aria-hidden="true">
		<Cover url={hit.cover_url} />
	</a>
	<div class="grid min-w-0 grid-cols-1 content-start gap-1">
		<div class="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
			<a
				href={bookHref(hit.asin)}
				class="min-w-0 text-base leading-snug font-semibold hover:underline"
			>
				{hit.title}
			</a>
			{#if standing}<StateWord {standing} />{/if}
		</div>
		<p class="flex flex-wrap items-center gap-x-1.5 text-sm text-fg-muted">
			<LanguageBadge language={hit.language} />
			{#each hit.authors as author, index (author)}
				<span>
					<a href={authorHref(author, hit.language)} class="hover:underline">{author}</a
					>{#if index < hit.authors.length - 1},{/if}
				</span>
			{/each}
		</p>
		{#if series}
			<p class="text-sm text-fg-muted">
				{#if series.asin}
					<a href={seriesHref(series.asin, hit.language)} class="hover:underline">
						{series.position
							? t('edition.seriesVolume', { series: series.name, position: series.position })
							: series.name}
					</a>
				{:else}
					{series.position
						? t('edition.seriesVolume', { series: series.name, position: series.position })
						: series.name}
				{/if}
			</p>
		{/if}
		{#if reasons.length > 0}
			<p class="text-xs text-fg-faint">{reasons.join(' · ')}</p>
		{/if}
		{#if note}<p class="text-sm">{note}</p>{/if}
	</div>
</li>
