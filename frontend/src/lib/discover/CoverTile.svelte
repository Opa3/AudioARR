<script lang="ts">
	import type { DiscoverHit } from '#lib/api/discover.ts';
	import { sameWish, wishOf } from '#lib/book/known.svelte.ts';
	import { isLocked } from '#lib/book/unlocking.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { barFraction } from '#lib/wishes/progress.ts';
	import { BookAudio } from '@lucide/svelte';
	import { bookHref } from './links.ts';

	/**
	 * One cover of a row or grid (AP-170, portal "Buch als Bühne"). Cover and title are one link
	 * that opens the book: a sheet over the view on phones, its page from 900px. Asking for it,
	 * saving it and listening happen there, nothing on the cover. Below it language and author,
	 * and where it stands as one word with its dot ("Bereit zum Hören", "Wird besorgt", ...),
	 * never as a sign alone. An announced book carries its release day on the cover.
	 */
	let {
		hit,
		position = null,
		wide = false
	}: {
		hit: DiscoverHit;
		/** Volume number when shown in a series. */
		position?: string | null;
		/** Fill the grid cell instead of a fixed width (grids, not rows). */
		wide?: boolean;
	} = $props();

	let failed = $state(false);
	/** What this tab learnt about a request for the book goes before what the row loaded. */
	const wish = $derived(wishOf(hit));
	// The bar of a download belongs to the request the row loaded it with.
	const progress = $derived(wish && sameWish(wish, hit.wish) ? (hit.progress ?? null) : null);
	const fraction = $derived(progress ? barFraction(progress) : null);
	const upcoming = $derived(
		hit.release_date !== null && hit.release_date > new Date().toISOString().slice(0, 10)
	);

	/** Where the book stands for the person who looks, in a word; null: it can be asked for. */
	const standing = $derived(
		portalState(
			{
				owned: hit.owned,
				status: wish?.status ?? null,
				progress,
				releaseDate: hit.release_date,
				locked: isLocked(hit),
				asksYou: wishAsks(wish)
			},
			i18n.locale
		)
	);
	// The release day, unless the word under the title says it already ("Erscheint am").
	const releaseOn = $derived(
		fraction === null && upcoming && hit.release_date && standing?.state !== 'release'
			? isUndated(hit.release_date)
				? t('discover.releaseOpen')
				: t('discover.releaseOn', { date: formatDate(hit.release_date, i18n.locale) })
			: null
	);
</script>

<!-- One column that never grows with its content: a long author line is cut, not the tile widened. -->
<article
	class={['relative grid grid-cols-1 content-start', wide ? 'w-full' : 'w-36 shrink-0 sm:w-42']}
	data-tour="tile"
>
	<!-- Pressed it gives a little; with a mouse over it the cover gets a frame and the title a line. -->
	<a
		href={bookHref(hit.asin)}
		class="group/tile grid grid-cols-1 content-start transition-transform duration-(--motion-press) ease-(--motion-ease-answer) active:scale-97"
	>
		<span
			class="relative block overflow-hidden rounded-cover bg-surface-sunken outline-1 -outline-offset-1 outline-fg/10 group-hover/tile:outline-2 group-hover/tile:outline-offset-2 group-hover/tile:outline-fg"
		>
			<!-- The cover fills a square that is laid out without it, whatever shape the picture has. -->
			<span class="relative block aspect-square">
				{#if hit.cover_url && !failed}
					<img
						src={hit.cover_url}
						alt=""
						loading="lazy"
						referrerpolicy="no-referrer"
						onerror={() => (failed = true)}
						class="absolute inset-0 size-full object-cover"
					/>
				{:else}
					<span class="grid size-full place-items-center text-fg-faint" aria-hidden="true">
						<BookAudio class="size-1/3" />
					</span>
				{/if}
			</span>

			{#if fraction !== null}
				<span class="absolute inset-x-0 bottom-0 h-1 bg-scrim" aria-hidden="true">
					<span
						class="block h-full bg-info"
						style:width={`${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`}
					></span>
				</span>
			{:else if releaseOn}
				<span
					class="absolute inset-x-0 bottom-0 bg-stage px-2 py-1 text-xs font-semibold text-scrim-fg"
					aria-hidden="true"
				>
					{releaseOn}
				</span>
			{/if}
		</span>

		<span
			class="mt-2 line-clamp-2 text-sm leading-tight font-semibold wrap-anywhere group-hover/tile:underline"
		>
			{#if position}<span class="text-fg-muted">{position}.</span>{/if}
			{hit.title}
			{#if releaseOn}<span class="sr-only">, {releaseOn}</span>{/if}
		</span>
	</a>
	<p class="mt-1 flex min-w-0 items-center gap-1.5 text-[0.8125rem] text-fg-muted">
		<LanguageBadge language={hit.language} />
		{#if hit.authors.length > 0}
			<span class="min-w-0 truncate" title={hit.authors.join(', ')}>{hit.authors.join(', ')}</span>
		{/if}
	</p>
	{#if standing}<StateWord {standing} class="mt-1" />{/if}
</article>
