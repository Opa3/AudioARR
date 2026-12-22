<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { Language } from '#lib/api/catalog.ts';
	import {
		listAuthors,
		listBooks,
		type AuthorSummary,
		type BookState,
		type LibraryBook
	} from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import BookRow from '#lib/library/BookRow.svelte';
	import CountsBar from '#lib/library/CountsBar.svelte';
	import GapsBoard from '#lib/library/GapsBoard.svelte';
	import InventoryStatus from '#lib/library/InventoryStatus.svelte';
	import { Library, Search } from '@lucide/svelte';

	const PAGE = 100;

	const views = ['authors', 'books', 'gaps'] as const;
	type View = (typeof views)[number];
	type StateChoice = BookState | 'all';

	const viewLabel: Record<View, MessageKey> = {
		authors: 'library.view.authors',
		books: 'library.view.books',
		gaps: 'library.view.gaps'
	};

	// View, filter and search live in the address so the back button keeps them.
	const view = $derived<View>(
		views.find((choice) => choice === page.url.searchParams.get('view')) ?? 'authors'
	);
	const urlLanguage = $derived<Language | null>(
		(['de', 'en'] as const).find((choice) => choice === page.url.searchParams.get('language')) ??
			null
	);
	const urlQuery = $derived(page.url.searchParams.get('q')?.trim() ?? '');
	const urlState = $derived<StateChoice>(
		(['owned', 'wished', 'missing'] as const).find(
			(choice) => choice === page.url.searchParams.get('state')
		) ?? 'all'
	);

	let query = $state(page.url.searchParams.get('q') ?? '');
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

	async function navigate(changes: Record<string, string | null>): Promise<void> {
		const params: Record<string, string> = Object.fromEntries(page.url.searchParams);
		for (const [key, value] of Object.entries(changes)) {
			if (value === null || value === '') delete params[key];
			else params[key] = value;
		}
		const search = new URLSearchParams(params).toString();
		await goto(search ? resolve(`/library?${search}`) : resolve('/library'), {
			reset: false,
			replace: true
		});
	}

	function filter(): { q?: string; state?: BookState } {
		return {
			q: urlQuery || undefined,
			state: urlState === 'all' ? undefined : urlState
		};
	}

	async function load(): Promise<void> {
		problem = null;
		try {
			if (view === 'gaps') return;
			if (view === 'authors') {
				authors = await listAuthors(urlQuery || undefined);
			} else {
				const loaded = await listBooks({ ...filter(), limit: PAGE });
				books = loaded;
				more = loaded.length === PAGE;
			}
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!books) return;
		loadingMore = true;
		try {
			const loaded = await listBooks({ ...filter(), limit: PAGE, offset: books.length });
			books.push(...loaded);
			more = loaded.length === PAGE;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	$effect(() => {
		void view;
		void urlQuery;
		void urlState;
		void version;
		authors = null;
		books = null;
		void load();
	});

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		void navigate({ q: query.trim() || null });
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const empty = $derived(
		view !== 'gaps' &&
			!urlQuery &&
			urlState === 'all' &&
			(view === 'authors' ? authors : books)?.length === 0
	);
</script>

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
			<form onsubmit={submit} class="flex min-w-0 flex-1 basis-64 gap-2" role="search">
				<label class="sr-only" for="library-query">{t('library.query')}</label>
				<input
					id="library-query"
					type="search"
					bind:value={query}
					maxlength="200"
					placeholder={t(view === 'authors' ? 'library.queryAuthors' : 'library.queryBooks')}
					autocomplete="off"
					class={[inputClass, 'min-w-0 flex-1']}
				/>
				<button
					type="submit"
					aria-label={t('catalog.search')}
					class="rounded-md border border-border px-3 py-1.5 text-fg-muted hover:bg-surface-sunken hover:text-fg"
				>
					<Search class="size-4" aria-hidden="true" />
				</button>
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
		{#if authors === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if authors.length === 0}
			<p class="text-fg-muted">{t('library.noAuthors')}</p>
		{:else}
			<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each authors as author (author.id)}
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
		<p class="text-fg-muted">{t('library.noBooks')}</p>
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each books as book (book.id)}
				<BookRow {book} />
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
