<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { Language } from '#lib/api/catalog.ts';
	import {
		listAuthors,
		listBooks,
		type AuthorSummary,
		type BookFilter,
		type BookState,
		type LibraryBook
	} from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import BookRow from '#lib/library/BookRow.svelte';
	import CountsBar from '#lib/library/CountsBar.svelte';
	import GapsBoard from '#lib/library/GapsBoard.svelte';
	import InventoryStatus from '#lib/library/InventoryStatus.svelte';
	import {
		authorSortLabel,
		authorSorts,
		bookSortLabel,
		bookSorts,
		findAuthors,
		pickSort,
		sortAuthors,
		sortDay
	} from '#lib/library/sorting.ts';
	import { Library, Search } from '@lucide/svelte';
	import { untrack } from 'svelte';

	const PAGE = 100;
	const TYPING_PAUSE_MS = 300;

	const views = ['authors', 'books', 'gaps'] as const;
	type View = (typeof views)[number];
	type StateChoice = BookState | 'all';

	const viewLabel: Record<View, MessageKey> = {
		authors: 'library.view.authors',
		books: 'library.view.books',
		gaps: 'library.view.gaps'
	};

	// View, filter, order and search live in the address so the back button keeps them.
	const view = $derived<View>(
		views.find((choice) => choice === page.url.searchParams.get('view')) ?? 'authors'
	);
	const urlLanguage = $derived<Language | null>(
		(['de', 'en'] as const).find((choice) => choice === page.url.searchParams.get('language')) ??
			null
	);
	const urlQuery = $derived(page.url.searchParams.get('q')?.trim() ?? '');
	const bookSort = $derived(pickSort(page.url.searchParams.get('sort'), bookSorts));
	const authorSort = $derived(pickSort(page.url.searchParams.get('sort'), authorSorts));
	const urlState = $derived<StateChoice>(
		(['owned', 'wished', 'missing'] as const).find(
			(choice) => choice === page.url.searchParams.get('state')
		) ?? 'all'
	);

	/** What the search field shows; the search follows after a short pause. */
	let typed = $state(page.url.searchParams.get('q') ?? '');
	/** What the books are searched for. */
	let search = $state(page.url.searchParams.get('q')?.trim() ?? '');
	let authors = $state<AuthorSummary[] | null>(null);
	let books = $state<LibraryBook[] | null>(null);
	let more = $state(false);
	let loadingMore = $state(false);
	let problem = $state<string | null>(null);
	/** Counts runs of the library reading, so lists load again after one. */
	let version = $state(0);

	const states = [
		{ value: 'all', label: 'library.filter.all' },
		{ value: 'owned', label: 'library.state.owned' },
		{ value: 'wished', label: 'library.state.wished' },
		{ value: 'missing', label: 'library.state.missing' }
	] as const satisfies readonly { value: StateChoice; label: MessageKey }[];

	/** What the address is on its way to: the next change builds on it, not on the old one. */
	let heading: Record<string, string> | null = null;

	async function navigate(changes: Record<string, string | null>): Promise<void> {
		const params = { ...(heading ?? Object.fromEntries(page.url.searchParams)) };
		for (const [key, value] of Object.entries(changes)) {
			if (value === null || value === '') delete params[key];
			else params[key] = value;
		}
		const query = new URLSearchParams(params).toString();
		heading = params;
		try {
			await goto(query ? resolve(`/library?${query}`) : resolve('/library'), {
				reset: false,
				replace: true
			});
		} catch {
			// A newer step took over.
		} finally {
			if (heading === params) heading = null;
		}
	}

	const filter = $derived<BookFilter>({
		q: search || undefined,
		state: urlState === 'all' ? undefined : urlState,
		sort: bookSort
	});

	function failed(cause: unknown): void {
		problem = problemOf(cause).message ?? t('error.network');
	}

	// The list stays while the next one loads, and only the newest answer counts.
	$effect(() => {
		void version;
		let current = true;
		problem = null;
		if (view === 'authors') {
			listAuthors().then(
				(loaded) => {
					if (current) authors = loaded;
				},
				(cause: unknown) => {
					if (current) failed(cause);
				}
			);
		} else if (view === 'books') {
			listBooks({ ...filter, limit: PAGE }).then(
				(loaded) => {
					if (!current) return;
					books = loaded;
					more = loaded.length === PAGE;
				},
				(cause: unknown) => {
					if (current) failed(cause);
				}
			);
		}
		return () => {
			current = false;
		};
	});

	async function loadMore(): Promise<void> {
		if (!books) return;
		const list = books;
		const asked = filter;
		loadingMore = true;
		try {
			const loaded = await listBooks({ ...asked, limit: PAGE, offset: list.length });
			// Searched or sorted differently meanwhile: this page belongs to a list that is gone.
			if (books !== list || filter !== asked) return;
			list.push(...loaded);
			more = loaded.length === PAGE;
		} catch (cause) {
			if (books === list) failed(cause);
		} finally {
			loadingMore = false;
		}
	}

	let pause: ReturnType<typeof setTimeout> | undefined;

	function typing(): void {
		clearTimeout(pause);
		pause = setTimeout(searchNow, TYPING_PAUSE_MS);
	}

	function searchNow(): void {
		clearTimeout(pause);
		if (typed.trim() === search) return;
		search = typed.trim();
		void navigate({ q: search });
	}

	// Back, the jump box or a link changed the address: the field shows what it holds.
	$effect(() => {
		const there = urlQuery;
		untrack(() => {
			if (heading !== null || there === search) return;
			clearTimeout(pause);
			typed = search = there;
		});
	});

	$effect(() => () => clearTimeout(pause));

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		searchNow();
	}

	function reset(): void {
		clearTimeout(pause);
		typed = search = '';
		void navigate({ q: null, state: null });
	}

	/** The usual order stays out of the address. */
	function sortBy(sort: string): void {
		void navigate({ sort: sort === bookSorts[0] || sort === authorSorts[0] ? null : sort });
	}

	/** Today as YYYY-MM-DD in local time, comparable with release dates. */
	function today(): string {
		const now = new Date();
		const month = String(now.getMonth() + 1).padStart(2, '0');
		const day = String(now.getDate()).padStart(2, '0');
		return `${now.getFullYear()}-${month}-${day}`;
	}

	function note(book: LibraryBook): string | null {
		const day = sortDay(book, bookSort, i18n.locale, today());
		return day && t(day.label, { date: day.date });
	}

	const shownAuthors = $derived(
		authors && sortAuthors(findAuthors(authors, typed), authorSort, i18n.locale)
	);

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const empty = $derived(
		view === 'authors'
			? authors?.length === 0
			: view === 'books' && !search && urlState === 'all' && books?.length === 0
	);
</script>

{#snippet nothing(text: MessageKey)}
	<div class="grid justify-items-start gap-3">
		<p class="text-fg-muted" role="status">{t(text)}</p>
		<button
			type="button"
			onclick={reset}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
		>
			{t('library.reset')}
		</button>
	</div>
{/snippet}

<PageHeader title={t('library.title')} />

<div class="grid max-w-4xl gap-4 uw:max-w-none">
	<InventoryStatus onfinish={() => version++} />

	<div class="flex flex-wrap items-center gap-2" data-tour="library-views">
		<div class="flex rounded-md border border-border text-sm" role="group">
			{#each views as choice (choice)}
				<button
					type="button"
					onclick={() => navigate({ view: choice === 'authors' ? null : choice })}
					aria-pressed={view === choice}
					class={[
						'px-3 py-1.5',
						view === choice ? 'bg-accent-soft text-fg' : 'text-fg-muted hover:text-fg'
					]}
				>
					{t(viewLabel[choice])}
				</button>
			{/each}
		</div>
		{#if view === 'gaps'}
			<label class="sr-only" for="library-language">{t('catalog.language')}</label>
			<select
				id="library-language"
				value={urlLanguage ?? ''}
				onchange={(event) => navigate({ language: event.currentTarget.value || null })}
				class={inputClass}
			>
				<option value="">{t('catalog.allLanguages')}</option>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
		{:else}
			<form onsubmit={submit} class="relative min-w-0 flex-1 basis-64" role="search">
				<label class="sr-only" for="library-query">{t('library.query')}</label>
				<Search
					class="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-fg-muted"
					aria-hidden="true"
				/>
				<input
					id="library-query"
					type="search"
					bind:value={typed}
					oninput={typing}
					maxlength="200"
					placeholder={t(view === 'authors' ? 'library.queryAuthors' : 'library.queryBooks')}
					autocomplete="off"
					class={[inputClass, 'w-full pl-8.5']}
				/>
			</form>
		{/if}
		{#if view === 'books'}
			<label class="sr-only" for="library-state">{t('library.filter.label')}</label>
			<select
				id="library-state"
				value={urlState}
				onchange={(event) =>
					navigate({
						state: event.currentTarget.value === 'all' ? null : event.currentTarget.value
					})}
				class={inputClass}
			>
				{#each states as choice (choice.value)}
					<option value={choice.value}>{t(choice.label)}</option>
				{/each}
			</select>
		{/if}
		{#if view !== 'gaps'}
			<label class="sr-only" for="library-sort">{t('library.sort.label')}</label>
			<select
				id="library-sort"
				value={view === 'books' ? bookSort : authorSort}
				onchange={(event) => sortBy(event.currentTarget.value)}
				class={inputClass}
			>
				{#if view === 'books'}
					{#each bookSorts as sort (sort)}
						<option value={sort}>{t(bookSortLabel[sort])}</option>
					{/each}
				{:else}
					{#each authorSorts as sort (sort)}
						<option value={sort}>{t(authorSortLabel[sort])}</option>
					{/each}
				{/if}
			</select>
		{/if}
	</div>

	{#if view === 'gaps'}
		<p class="text-sm text-fg-muted">{t('gaps.help')}</p>
		<GapsBoard area="admin" language={urlLanguage} {version} />
	{:else if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if empty}
		<div
			class="grid justify-items-center gap-2 rounded-lg border border-dashed border-border bg-surface-raised px-6 py-16 text-center text-fg-muted"
		>
			<Library class="size-10" aria-hidden="true" />
			<p class="max-w-md text-fg">{t('library.empty')}</p>
			<a href={resolve('/wishes')} class="text-sm link">
				{t('library.toWishes')}
			</a>
		</div>
	{:else if view === 'authors'}
		{#if shownAuthors === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if shownAuthors.length === 0}
			{@render nothing('library.noAuthors')}
		{:else}
			<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each shownAuthors as author (author.id)}
					<li class="grid gap-1.5 px-4 py-3 sm:grid-cols-[1fr_16rem] sm:items-center sm:gap-6">
						<div>
							<a
								href={resolve('/library/authors/[id]', { id: String(author.id) })}
								class="font-medium hover:underline"
							>
								{author.name}
							</a>
							{#if author.monitored}
								<span class="ml-2 rounded-full bg-surface-sunken px-2 py-0.5 text-xs text-fg-muted">
									{t('monitor.badge')}
								</span>
							{/if}
							{#if author.series > 0}
								<p class="text-sm text-fg-muted">
									{t('library.seriesCount', { count: author.series })}
								</p>
							{/if}
						</div>
						<CountsBar counts={author} />
					</li>
				{/each}
			</ul>
		{/if}
	{:else if books === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if books.length === 0}
		{@render nothing('library.noBooks')}
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each books as book (book.id)}
				<BookRow {book} note={note(book)} />
			{/each}
		</ul>
		{#if more}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class="justify-self-start rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}
</div>
