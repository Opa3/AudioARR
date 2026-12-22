<script lang="ts">
	import { page } from '$app/state';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		listFollows,
		listWatchlist,
		unfollowSeries,
		unwatchBook,
		type SeriesFollow,
		type WatchlistItem,
		type WatchState
	} from '#lib/api/watchlist.ts';
	import { bookHref, seriesHref } from '#lib/discover/links.ts';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { BookAudio, X } from '@lucide/svelte';
	import { loadWatching, watching } from './watching.svelte.ts';

	/**
	 * The own watchlist and followed series (AP-182). The page of the watchlist has the title
	 * itself and leaves out the heading here.
	 */
	let { heading = true }: { heading?: boolean } = $props();

	let items = $state<WatchlistItem[] | null>(null);
	let follows = $state<SeriesFollow[]>([]);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			[items, follows] = await Promise.all([listWatchlist(), listFollows()]);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void load();
	});

	const stateLabel: Record<WatchState, MessageKey> = {
		upcoming: 'watchlist.state.upcoming',
		released: 'watchlist.state.released',
		requested: 'watchlist.state.requested',
		owned: 'watchlist.state.owned'
	};

	/** A book only kept in mind ("Für später merken") waits for nobody on its release day. */
	function stateText(item: WatchlistItem): string {
		if (item.state === 'upcoming' && !item.request_on_release) return t('portal.savedNotOut');
		return t(stateLabel[item.state]);
	}

	function when(item: WatchlistItem): string | null {
		const date = item.book.release_date;
		if (!date) return null;
		if (isUndated(date)) return t('watchlist.comesOpen');
		const shown = formatDate(date, i18n.locale);
		// By the date, not the state: an announced volume of a requested series is "requested".
		return date > new Date().toISOString().slice(0, 10)
			? t('watchlist.comesOut', { date: shown })
			: t('watchlist.cameOut', { date: shown });
	}

	async function remove(item: WatchlistItem): Promise<void> {
		problem = null;
		try {
			await unwatchBook(item.id);
			items = items?.filter((other) => other.id !== item.id) ?? null;
			await loadWatching(page.data.auth?.user);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function unfollow(follow: SeriesFollow): Promise<void> {
		problem = null;
		try {
			await unfollowSeries(follow.id);
			await Promise.all([load(), loadWatching(page.data.auth?.user)]);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}
</script>

<section class="grid gap-3" aria-label={t('watchlist.title')}>
	<div class="grid gap-0.5">
		{#if heading}<h2 class="font-semibold">{t('watchlist.title')}</h2>{/if}
		<p class="text-sm text-fg-muted">{t('watchlist.help')}</p>
	</div>
	{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
	{#if items === null}
		<p class="text-sm text-fg-muted">{t('common.loading')}</p>
	{:else if items.length === 0}
		<p class="text-sm text-fg-muted">{t('watchlist.empty')}</p>
	{:else}
		<ul class="grid gap-2">
			{#each items as item (item.id)}
				<li class="flex items-center gap-3">
					<span
						class="relative grid size-12 shrink-0 place-items-center overflow-hidden rounded border border-border bg-surface-sunken"
					>
						<BookAudio class="size-5 text-fg-muted" aria-hidden="true" />
						{#if item.book.cover_url}
							<img
								src={item.book.cover_url}
								alt=""
								loading="lazy"
								referrerpolicy="no-referrer"
								onerror={(event) => (event.currentTarget as HTMLImageElement).remove()}
								class="absolute inset-0 size-full object-cover"
							/>
						{/if}
					</span>
					<div class="grid min-w-0 flex-1 gap-0.5 text-sm">
						{#if item.book.asin}
							<a href={bookHref(item.book.asin)} class="truncate font-medium hover:underline">
								{item.book.title}
							</a>
						{:else}
							<span class="truncate font-medium">{item.book.title}</span>
						{/if}
						<span class="truncate text-xs text-fg-muted">
							{[
								item.book.authors.join(', '),
								item.book.series
									? `${item.book.series}${item.book.position ? ` ${item.book.position}` : ''}`
									: null,
								when(item)
							]
								.filter(Boolean)
								.join(' · ')}
						</span>
						<span class="text-xs">
							<span class={item.state === 'released' ? 'text-accent' : 'text-fg-muted'}>
								{stateText(item)}
							</span>
							{#if item.outcome === 'not_allowed'}
								<!-- No red in the request app: a fact to know, nothing broke. -->
								<span class="text-fg">· {t('watchlist.notAllowed')}</span>
							{/if}
						</span>
					</div>
					<button
						type="button"
						onclick={() => remove(item)}
						title={t('watchlist.remove')}
						class="grid size-8 shrink-0 place-items-center rounded-md text-fg-muted hover:bg-surface-sunken hover:text-fg"
					>
						<X class="size-4" aria-hidden="true" />
						<span class="sr-only">{t('watchlist.removeNamed', { title: item.book.title })}</span>
					</button>
				</li>
			{/each}
		</ul>
	{/if}
	{#if follows.length > 0}
		<div class="grid gap-1.5">
			<h3 class="text-sm font-semibold">{t('watchlist.series')}</h3>
			<ul class="flex flex-wrap gap-2">
				{#each follows as follow (follow.id)}
					<li
						class="inline-flex items-center gap-1 rounded-full border border-border py-0.5 pr-1 pl-3 text-sm"
					>
						{#if follow.asin}
							<a href={seriesHref(follow.asin)} class="hover:underline">{follow.name}</a>
						{:else}
							{follow.name}
						{/if}
						{#if watching.canFollow}
							<button
								type="button"
								onclick={() => unfollow(follow)}
								title={t('watchlist.unfollow')}
								class="grid size-6 place-items-center rounded-full text-fg-muted hover:bg-surface-sunken hover:text-fg"
							>
								<X class="size-3.5" aria-hidden="true" />
								<span class="sr-only">{t('watchlist.unfollowNamed', { name: follow.name })}</span>
							</button>
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</section>
