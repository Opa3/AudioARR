<script module lang="ts">
	import type { CatalogHit as Hit } from '#lib/api/catalog.ts';
	import type { Media } from './books.ts';

	/** The last search and the chosen kind, kept while the tab lives: coming back shows them. */
	let lastFound: { key: string; query: string; hits: Hit[] } | null = null;
	let lastMedia: Media = 'audio';
</script>

<script lang="ts">
	import { page } from '$app/state';
	import { searchCatalog, type CatalogHit, type Language } from '#lib/api/catalog.ts';
	import { getRow, listRows, type DiscoverRowKey } from '#lib/api/discover.ts';
	import { ebookConfig, ownEbooks, type Ebook } from '#lib/api/ebooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { listWishes, type Wish } from '#lib/api/wishes.ts';
	import { defaultLanguage, languageParam, onDefaultLanguage } from '#lib/discover/language.ts';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import {
		languageHrefOf,
		SEARCH_DEBOUNCE_MS,
		SEARCH_MIN,
		searchedFor,
		typedIn
	} from '#lib/discover/search.ts';
	import { followTyping } from '#lib/discover/searching.ts';
	import EbookCover from '#lib/ebooks/EbookCover.svelte';
	import { portraits, seekPortraits } from '#lib/ebooks/portraits.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import Choice from '#lib/portal/Choice.svelte';
	import Circles from '#lib/recap/Circles.svelte';
	import { reloadRecap, visitRecap } from '#lib/recap/recap.svelte.ts';
	import { readStored, writeStored } from '#lib/storage.ts';
	import { look } from '#lib/theme.svelte.ts';
	import { goto } from '$app/navigation';
	import { BookAudio, BookOpen, Search, X } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { currentEbooks, ebookOf } from './books.ts';
	import Downloads from './Downloads.svelte';
	import EbookByHand from './EbookByHand.svelte';
	import SelectedBook from './SelectedBook.svelte';
	import Shelf from './Shelf.svelte';

	/**
	 * The start of the request app as a bookshelf (docs/portal.md): one search for audiobooks and
	 * e-books, the hits as books on a shelf or as a list, the picked book on its card, and what
	 * is on its way. Without a search: the rows of the start page as shelves.
	 */
	const login = $derived(page.data.auth?.user?.name ?? '');

	// --- audiobooks or e-books ------------------------------------------------------------

	let ebooksOn = $state(false);
	/** The server can look for the upright covers of e-books. */
	let upright = $state(false);
	$effect(() => {
		ebookConfig().then(
			(config) => {
				ebooksOn = config.enabled;
				upright = config.portrait_covers;
			},
			() => (ebooksOn = upright = false)
		);
	});
	let wantedMedia = $state<Media>(lastMedia);
	const media = $derived<Media>(ebooksOn ? wantedMedia : 'audio');

	function chooseMedia(next: Media): void {
		wantedMedia = lastMedia = next;
	}

	const VIEW_KEY = 'audioarr.shelfview';
	let view = $state<'shelf' | 'list'>(readStored(VIEW_KEY) === 'list' ? 'list' : 'shelf');

	function chooseView(next: 'shelf' | 'list'): void {
		view = next;
		writeStored(VIEW_KEY, next);
	}

	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred ??= language));
		return onDefaultLanguage((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	async function chooseLanguage(next: Language): Promise<void> {
		await goto(languageHrefOf(page.url, next), {
			replace: true,
			reset: false,
			state: page.state.search ? { search: true } : {}
		});
	}

	// --- the search: what is typed lives in the address, as on the classic start ----------

	let typed = $state(typedIn(page.url));
	let asked = typedIn(page.url);
	let pause: ReturnType<typeof setTimeout> | undefined;
	const query = $derived(searchedFor(page.url));

	function write(): void {
		clearTimeout(pause);
		if (page.state.book || page.state.story !== undefined) return;
		const text = typed.trim();
		asked = text.length >= SEARCH_MIN ? text : '';
		void followTyping(typed);
	}

	function typing(): void {
		clearTimeout(pause);
		if (typed.trim().length >= SEARCH_MIN) pause = setTimeout(write, SEARCH_DEBOUNCE_MS);
		else write();
	}

	// Back, Forward or a link changed the address: the field shows what it holds.
	$effect(() => {
		const there = typedIn(page.url);
		untrack(() => {
			if (there === asked) return;
			clearTimeout(pause);
			typed = asked = there;
		});
	});
	$effect(() => () => clearTimeout(pause));

	let found = $state.raw<typeof lastFound>(null);
	let problem = $state<string | null>(null);
	let attempt = $state(0);
	const key = $derived(JSON.stringify([login, language, query]));

	$effect(() => {
		const text = query;
		const filter = language;
		const wanted = key;
		void attempt;
		if (text === '' || filter === null) {
			if (text === '') found = null;
			problem = null;
			return;
		}
		if (lastFound?.key === wanted) {
			found = lastFound;
			return;
		}
		let current = true;
		problem = null;
		searchCatalog(text, filter).then(
			(hits) => {
				if (current) found = lastFound = { key: wanted, query: text, hits };
			},
			(cause: unknown) => {
				if (current) problem = problemOf(cause).message ?? t('error.network');
			}
		);
		return () => {
			current = false;
		};
	});
	const settled = $derived(found !== null && found.key === key);

	// The list shows all hits at once; a shelf asks for its own books (Shelf.svelte).
	$effect(() => {
		const results = found;
		const filter = language;
		if (view !== 'list' || media !== 'ebook' || !upright || !results || !filter) return;
		return untrack(() =>
			seekPortraits({ books: results.hits, language: filter, query: results.query })
		);
	});

	// --- the picked book ------------------------------------------------------------------

	/** The picked book of each shelf (by its name); the search starts with its best match. */
	const picked = new SvelteMap<string, string | null>();
	let lastKey = '';
	$effect(() => {
		const results = found;
		untrack(() => {
			if (results && results.key !== lastKey) {
				lastKey = results.key;
				picked.set('search', results.hits[0]?.asin ?? null);
			}
		});
	});

	function pick(shelf: string, book: CatalogHit): void {
		picked.set(shelf, book.asin);
	}

	function bookOf(shelf: string, books: readonly CatalogHit[]): CatalogHit | null {
		return books.find((book) => book.asin === picked.get(shelf)) ?? null;
	}

	// --- what is on its way ----------------------------------------------------------------

	let wishes = $state.raw<Wish[]>([]);
	let ebooks = $state.raw<Ebook[]>([]);

	async function loadOwn(who: string): Promise<void> {
		if (!who) return;
		const [audio, own] = await Promise.allSettled([
			listWishes(['downloading', 'importing', 'converting', 'needs_attention'], {
				requestedBy: who
			}),
			ownEbooks()
		]);
		if (audio.status === 'fulfilled') wishes = audio.value;
		if (own.status === 'fulfilled') ebooks = own.value;
	}

	$effect(() => {
		const who = login;
		void loadOwn(who);
		return reloadOnLive(() => void loadOwn(who), { kinds: ['wish.', 'import.', 'ebook.'] });
	});

	// How far a download is changes without an event: look again while something loads.
	const loading = $derived(
		wishes.length > 0 || ebooks.some((ebook) => ebook.status === 'downloading')
	);
	$effect(() => {
		if (!loading) return;
		const who = login;
		const timer = setInterval(() => void loadOwn(who), 10_000);
		return () => clearInterval(timer);
	});
	const listedEbooks = $derived(currentEbooks(ebooks, Date.now()));

	function addEbook(ebook: Ebook): void {
		ebooks = [ebook, ...ebooks.filter((other) => other.id !== ebook.id)];
	}

	// --- without a search: the rows of the start page as shelves ---------------------------

	interface Row {
		key: DiscoverRowKey;
		title: string;
		books: CatalogHit[];
	}

	const SHELVES = 3;
	/** Rows that need their own cards stay with the classic start page. */
	const NOT_A_SHELF: readonly DiscoverRowKey[] = [
		'continue_listening',
		'recent_requests',
		'ai_recommendations'
	];
	let rows = $state.raw<Row[] | null>(null);

	function rowTitle(row: DiscoverRowKey, subject: string | null | undefined): string {
		if (subject && row === 'because_requested') {
			return t('discover.rowAbout.because_requested', { title: subject });
		}
		if (subject && row === 'more_by_author') {
			return t('discover.rowAbout.more_by_author', { name: subject });
		}
		if (subject && row === 'more_with_narrator') {
			return t('discover.rowAbout.more_with_narrator', { name: subject });
		}
		return t(`discover.row.${row}`);
	}

	$effect(() => {
		const wanted = language;
		if (wanted === null) return;
		let current = true;
		void (async () => {
			const keys = (await listRows()).map((row) => row.key);
			const shelves: Row[] = [];
			for (const row of keys.filter((row) => !NOT_A_SHELF.includes(row))) {
				if (shelves.length >= SHELVES || !current) break;
				const found = await getRow(row, wanted).catch(() => null);
				if (found && found.items.length > 0) {
					shelves.push({ key: row, title: rowTitle(row, found.subject), books: found.items });
					if (current) rows = [...shelves];
				}
			}
			if (current) rows = shelves;
		})().catch(() => {
			if (current) rows = [];
		});
		return () => {
			current = false;
		};
	});

	// "Seit deinem letzten Besuch" works here as on the classic start.
	$effect(() => {
		const who = login || null;
		untrack(() => void visitRecap(who));
	});
	$effect(() =>
		reloadOnLive(() => void reloadRecap(), { kinds: ['wish.', 'import.', 'release.'] })
	);

	const segment =
		'inline-flex min-h-9 items-center gap-1.5 rounded-full px-3.5 text-sm font-bold text-fg-muted hover:text-fg aria-checked:bg-fg aria-checked:text-surface';
</script>

<svelte:head>
	<title>{t('discover.title')} · AudioARR</title>
</svelte:head>

<header class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
	<h1
		tabindex="-1"
		class="min-w-0 font-title text-[1.75rem] leading-tight text-balance italic focus:outline-none desktop:text-4xl"
	>
		{t(ebooksOn ? 'shelf.heading' : 'portal.search.heading')}
	</h1>
	<div class="flex shrink-0 items-center gap-2">
		{#if language}<LanguageFilter value={language} onchange={chooseLanguage} />{/if}
		<button
			type="button"
			onclick={() => (look.current = 'classic')}
			class="min-h-9 rounded-md px-2 text-sm text-fg-muted underline underline-offset-4 hover:text-fg"
		>
			{t('shelf.switchClassic')}
		</button>
	</div>
</header>

<form
	role="search"
	data-tour="search"
	onsubmit={(event) => {
		event.preventDefault();
		write();
		(document.activeElement as HTMLElement | null)?.blur();
	}}
	class="mt-4 flex flex-wrap items-center gap-2 rounded-[1.75rem] border border-border bg-surface-raised p-1.5 desktop:max-w-[46rem] desktop:flex-nowrap"
>
	{#if ebooksOn}
		<div
			role="radiogroup"
			aria-label={t('shelf.media.label')}
			class="flex w-full gap-1 rounded-full bg-surface-sunken p-1 desktop:w-auto"
		>
			{#each ['audio', 'ebook'] as const as choice (choice)}
				<button
					type="button"
					role="radio"
					aria-checked={media === choice}
					onclick={() => chooseMedia(choice)}
					class={[segment, 'flex-1 justify-center']}
				>
					{#if choice === 'audio'}
						<BookAudio class="size-4" aria-hidden="true" />
					{:else}
						<BookOpen class="size-4" aria-hidden="true" />
					{/if}
					{t(`shelf.media.${choice}`)}
				</button>
			{/each}
		</div>
	{/if}
	<input
		bind:value={typed}
		oninput={typing}
		type="search"
		placeholder={t('shelf.search.placeholder')}
		aria-label={t('shelf.search.label')}
		autocomplete="off"
		enterkeyhint="search"
		class="h-12 min-w-0 flex-1 appearance-none bg-transparent px-3 text-base text-fg outline-none placeholder:text-fg-faint [&::-webkit-search-cancel-button]:appearance-none"
	/>
	{#if typed !== ''}
		<button
			type="button"
			onclick={() => {
				typed = '';
				write();
			}}
			aria-label={t('shelf.search.clear')}
			class="grid size-11 shrink-0 place-items-center rounded-full text-fg-muted hover:text-fg"
		>
			<X class="size-4.5" aria-hidden="true" />
		</button>
	{/if}
	<button
		type="submit"
		aria-label={t('shelf.search.go')}
		class="grid size-12 shrink-0 place-items-center rounded-full bg-accent text-accent-fg transition-transform duration-(--motion-press) active:scale-95"
	>
		<Search class="size-5" strokeWidth={2.6} aria-hidden="true" />
	</button>
</form>

<div class="mt-7 grid gap-9">
	{#if query}
		<section aria-labelledby="shelf-results" aria-busy={!settled && !problem}>
			<div class="mb-2 flex items-center justify-between gap-3">
				<h2 id="shelf-results" class="min-w-0 title-section wrap-anywhere">
					{#if settled && found}
						{found.hits.length === 1
							? t('shelf.resultsOne', { query: found.query })
							: t('shelf.results', { count: found.hits.length, query: found.query })}
					{:else}
						{t('discover.search.searching')}
					{/if}
				</h2>
				<div class="w-36 shrink-0 desktop:w-44">
					<Choice
						labelledby="shelf-results"
						value={view}
						options={[
							{ value: 'shelf', label: t('shelf.view.shelf') },
							{ value: 'list', label: t('shelf.view.list') }
						]}
						onchange={chooseView}
					/>
				</div>
			</div>

			{#if problem}
				<div class="grid justify-items-start gap-3" role="alert">
					<p>{problem}</p>
					<button
						type="button"
						onclick={() => attempt++}
						class="min-h-button-sm rounded-button border border-border px-4 font-bold"
					>
						{t('portal.book.retry')}
					</button>
				</div>
			{:else if found && found.hits.length === 0}
				<p class="py-4 wrap-anywhere text-fg-muted">
					{t('shelf.none', { query: found.query })}
				</p>
			{:else if found}
				{@const hits = found.hits}
				{@const book = bookOf('search', hits)}
				{#if view === 'shelf'}
					<div class="grid gap-5">
						<Shelf
							books={hits}
							{media}
							selected={book?.asin ?? null}
							onselect={(next) => pick('search', next)}
							label={t('shelf.resultsLabel', { query: found.query })}
							best
							{upright}
							query={found.query}
						/>
						{#if book}
							<SelectedBook
								{book}
								{media}
								best={book.asin === hits[0]?.asin}
								{ebooks}
								onebook={addEbook}
							/>
						{/if}
					</div>
				{:else}
					<ul class="grid gap-2">
						{#each hits as hit (hit.asin)}
							<li class="grid gap-2">
								{#if book?.asin === hit.asin}
									<SelectedBook
										book={hit}
										{media}
										best={hit.asin === hits[0]?.asin}
										cover
										{ebooks}
										onebook={addEbook}
									/>
								{:else}
									<button
										type="button"
										onclick={() => pick('search', hit)}
										data-shelf-book={hit.asin}
										class="flex w-full items-center gap-3 rounded-panel border border-border bg-surface-raised p-2.5 text-left hover:bg-surface-hover"
									>
										{#if media === 'ebook'}
											<EbookCover portrait={portraits.of(hit.asin)} square={hit.cover_url} />
										{:else if hit.cover_url}
											<img
												src={hit.cover_url}
												alt=""
												loading="lazy"
												referrerpolicy="no-referrer"
												class="size-14 shrink-0 rounded-cover object-cover"
											/>
										{:else}
											<span
												class="grid size-14 shrink-0 place-items-center rounded-cover bg-surface-sunken"
											>
												<BookAudio class="size-6 text-fg-faint" aria-hidden="true" />
											</span>
										{/if}
										<span class="grid min-w-0 flex-1">
											<span class="truncate font-bold">{hit.title}</span>
											<span class="truncate text-sm text-fg-muted">{hit.authors.join(', ')}</span>
										</span>
										{#if media === 'ebook' ? ebookOf(hit, ebooks) : hit.owned || hit.wish}
											<span class="shrink-0 text-xs font-bold text-ok">
												{t('shelf.already')}
											</span>
										{/if}
									</button>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
		</section>
		{#if media === 'ebook' && language && settled}
			<EbookByHand {query} {language} onebook={addEbook} />
		{/if}
	{/if}

	<Downloads {wishes} ebooks={listedEbooks} onchange={() => void loadOwn(login)} />

	{#if !query}
		<Circles />
		{#each rows ?? [] as row (row.key)}
			{@const book = bookOf(row.key, row.books)}
			<section aria-labelledby={`shelf-row-${row.key}`}>
				<h2 id={`shelf-row-${row.key}`} class="mb-1 title-section">{row.title}</h2>
				<div class="grid gap-5">
					<Shelf
						books={row.books}
						{media}
						selected={book?.asin ?? null}
						onselect={(next) => pick(row.key, next)}
						label={row.title}
						{upright}
					/>
					{#if book}
						<SelectedBook {book} {media} {ebooks} onebook={addEbook} />
					{/if}
				</div>
			</section>
		{/each}
		{#if rows === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{/if}
	{/if}
</div>
