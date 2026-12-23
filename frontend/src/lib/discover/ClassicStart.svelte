<script module lang="ts">
	import type { CatalogHit as Hit } from '#lib/api/catalog.ts';

	/** What a search found, for whom, in which language. */
	interface Found {
		key: string;
		query: string;
		hits: Hit[];
	}

	function searchKey(login: string, query: string, language: string): string {
		return JSON.stringify([login, language, query]);
	}

	/**
	 * The last search, kept while the tab lives: Back from a book's page (from 900px) shows its
	 * results again at once instead of searching anew.
	 */
	let lastFound: Found | null = null;
	/** What screen readers last heard about, so that coming back does not say it again. */
	let said: string | null = null;
</script>

<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { isAdmin } from '#lib/api/auth.ts';
	import { searchCatalog, type Language } from '#lib/api/catalog.ts';
	import {
		getRow,
		listRows,
		type DiscoverRow,
		type DiscoverRowKey,
		type DiscoverRowItems
	} from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { tapShield } from '#lib/book/shield.ts';
	import AiRecommendationRow from '#lib/discover/AiRecommendationRow.svelte';
	import ContinueListening from '#lib/discover/ContinueListening.svelte';
	import CoverRow from '#lib/discover/CoverRow.svelte';
	import Featured from '#lib/discover/Featured.svelte';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import { defaultLanguage, languageParam, onDefaultLanguage } from '#lib/discover/language.ts';
	import RequestCards from '#lib/discover/RequestCards.svelte';
	import RowEditor from '#lib/discover/RowEditor.svelte';
	import {
		SEARCH_ANNOUNCE_MS,
		SEARCH_DEBOUNCE_MS,
		SEARCH_MIN,
		languageHrefOf,
		searchedFor,
		typedIn
	} from '#lib/discover/search.ts';
	import SearchField from '#lib/discover/SearchField.svelte';
	import { closeSearch, followed, followTyping } from '#lib/discover/searching.ts';
	import SearchResults from '#lib/discover/SearchResults.svelte';
	import {
		focusAfterSuggestion,
		offeredSuggestion,
		suggestions,
		type Suggested
	} from '#lib/discover/suggestions.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { look } from '#lib/theme.svelte.ts';
	import { announce } from '#lib/portal/toast.svelte.ts';
	import Circles from '#lib/recap/Circles.svelte';
	import { reloadRecap, visitRecap } from '#lib/recap/recap.svelte.ts';
	import { LibraryBig, Settings2 } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';

	// The start of the request app (AP-170, docs/entdecken.md, prototype-spec §4): "Was möchtest du
	// hören?", the search, and rows of covers in one language. While a search runs, its results
	// take the place of the rows.
	const admin = $derived(isAdmin(page.data.auth?.user));

	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred ??= language));
		// Chosen anew in the introduction, which shows over this page: follow at once.
		return onDefaultLanguage((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	let rows = $state<DiscoverRow[] | null>(null);
	/** Whom the rows of own requests follow from, once loaded (AP-175). */
	let subjects = $state<Partial<Record<DiscoverRowKey, string>>>({});
	let problem = $state<string | null>(null);
	let editing = $state(false);

	// What a row holds, asked for once: the suggestion at the top takes its books from the rows.
	// eslint-disable-next-line svelte/prefer-svelte-reactivity -- a cache, nothing renders from it
	const loaded = new Map<string, Promise<DiscoverRowItems>>();

	async function loadRows(): Promise<void> {
		problem = null;
		loaded.clear();
		try {
			rows = await listRows();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void loadRows();
	});

	/** Another language: the search stays, and so does its entry in the history. */
	async function choose(next: Language): Promise<void> {
		await goto(languageHrefOf(page.url, next), {
			replace: true,
			reset: false,
			state: page.state.search ? { search: true } : {}
		});
	}

	// The search (prototype-spec §4.1, §4.2; `lib/discover/searching.ts`). What is typed goes into
	// the address after a short pause; under two characters at once, and the rows come back.
	let heading = $state<HTMLElement | null>(null);
	let typed = $state(typedIn(page.url));
	/** What the field last asked the address to hold: the query, '' for none. */
	let asked = typedIn(page.url);
	/** A book lay over the view when the pause ended: the address follows once it closed. */
	let owed = false;
	let pause: ReturnType<typeof setTimeout> | undefined;
	const query = $derived(searchedFor(page.url));
	const login = $derived(page.data.auth?.user?.name ?? '');

	function wait(): void {
		clearTimeout(pause);
		pause = undefined;
	}

	// "Seit deinem letzten Besuch" (prototype-spec §4.3, `lib/recap/`): loaded once per visit and
	// again on news about the own requests, but not while the story is open over the page (the
	// app frame, which hosts it, holds the loads meanwhile).
	$effect(() => {
		const who = login || null;
		untrack(() => void visitRecap(who));
	});
	$effect(() =>
		reloadOnLive(() => void reloadRecap(), { kinds: ['wish.', 'import.', 'release.'] })
	);

	/** The person typed or cleared the field. */
	function typing(): void {
		wait();
		focusFor = null;
		if (typed.trim().length >= SEARCH_MIN) pause = setTimeout(write, SEARCH_DEBOUNCE_MS);
		else write();
	}

	function write(): void {
		pause = undefined;
		if (page.state.book || page.state.story !== undefined) {
			owed = true;
			return;
		}
		const text = typed.trim();
		asked = text.length >= SEARCH_MIN ? text : '';
		void followTyping(typed);
	}

	$effect(() => {
		if (page.state.book || page.state.story !== undefined || !owed) return;
		owed = false;
		untrack(write);
	});

	// Back, Forward, the tab or a link changed the address: the field shows what it holds, once
	// the steps on their way to what was typed are done.
	$effect(() => {
		void page.url;
		untrack(() => void followed().then(adopt));
	});

	function adopt(): void {
		const there = typedIn(page.url);
		if (there === asked) return;
		wait();
		owed = false;
		focusFor = null;
		asked = there;
		typed = there;
	}

	// Gone to another page: a pause still running writes nothing.
	$effect(() => wait);

	let found = $state.raw<Found | null>(null);
	let searchProblem = $state<string | null>(null);
	/** A new try after a failure. */
	let attempt = $state(0);

	$effect(() => {
		const text = query;
		const filter = language;
		const who = login;
		void attempt;
		if (text === '') {
			found = null;
			searchProblem = null;
			said = null;
			return;
		}
		if (filter === null) return;
		const key = searchKey(who, text, filter);
		if (lastFound?.key === key) {
			found = lastFound;
			searchProblem = null;
			return;
		}
		let current = true;
		searchProblem = null;
		searchCatalog(text, filter).then(
			(hits) => {
				if (!current) return;
				found = lastFound = { key, query: text, hits };
				searchProblem = null;
			},
			(cause: unknown) => {
				if (!current) return;
				searchProblem = t(
					problemOf(cause).status === null ? 'error.network' : 'portal.book.failed'
				);
			}
		);
		return () => {
			current = false;
		};
	});

	const settled = $derived(
		found !== null && language !== null && found.key === searchKey(login, query, language)
	);

	// Screen readers hear what came of it once the results stop changing; not when the focus went
	// to the heading meanwhile, which says it (after "Meintest du").
	$effect(() => {
		if (!settled || !found || found.key === said) return;
		const { key, hits } = found;
		const words =
			hits.length === 0
				? t('portal.search.nothing')
				: hits.length === 1
					? t('portal.search.hitsOne')
					: t('portal.search.hits', { count: hits.length });
		const timer = setTimeout(() => {
			if (said === key) return;
			said = key;
			announce(words);
		}, SEARCH_ANNOUNCE_MS);
		return () => clearTimeout(timer);
	});

	// "Meintest du „…“?" (prototype-spec §4.2): a search without hits asks the catalog for a name
	// close to it, once per query (`lib/discover/suggestions.ts`). An answer for a search that is
	// no longer shown is dropped; a failure shows nothing. Screen readers still hear only
	// "Nichts gefunden".
	let suggested = $state.raw<Suggested | null>(null);
	$effect(() => {
		const empty = settled && found !== null && found.hits.length === 0 ? found.query : null;
		if (empty === null) return;
		let current = true;
		void suggestions.ask(empty).then((title) => {
			if (current) suggested = { query: empty, title };
		});
		return () => {
			current = false;
		};
	});
	const suggestion = $derived(found === null ? null : offeredSuggestion(found.query, suggested));

	/** "Meintest du" was taken: once its search is there, its heading takes the focus. */
	let focusFor = $state<string | null>(null);
	let results = $state<HTMLElement | null>(null);

	/**
	 * The suggestion is searched for as if it had been typed: it stands in the field, and the
	 * address takes it into the search's one entry of the history (replaced, not a new one).
	 */
	function takeSuggestion(title: string): void {
		tapShield.shield();
		wait();
		owed = false;
		typed = title;
		asked = title;
		focusFor = title;
		void followTyping(title);
	}

	// The button went with the search it belonged to: the focus goes to the heading of what the
	// suggestion found (or to "Noch einmal versuchen"), unless the person moved it meanwhile. The
	// heading says what came of it, so the live region stays quiet for that search.
	$effect(() => {
		const wanted = focusFor;
		if (wanted === null) return;
		const target = focusAfterSuggestion(wanted, {
			query,
			shown: found?.query ?? null,
			settled,
			failed: searchProblem !== null
		});
		if (target === null) return;
		focusFor = null;
		const key = found?.key ?? null;
		void tick().then(() => {
			const active = document.activeElement;
			if (active && active !== document.body && !results?.contains(active)) return;
			const into = results?.querySelector<HTMLElement>(target === 'retry' ? 'button' : 'h2');
			if (!into) return;
			if (target === 'heading') said = key;
			into.focus();
		});
	});

	/**
	 * "Zurück zu „Entdecken“": the search closes, the page goes to the top and the focus to its
	 * heading. The rest of the tap does not land on what comes back under it.
	 */
	async function backToStart(): Promise<void> {
		tapShield.shield();
		wait();
		owed = false;
		focusFor = null;
		typed = '';
		asked = '';
		await closeSearch();
		window.scrollTo(0, 0);
		heading?.focus({ preventScroll: true });
	}

	function rowTitle(key: DiscoverRowKey, subject: string | undefined): string {
		if (subject && key === 'because_requested') {
			return t('discover.rowAbout.because_requested', { title: subject });
		}
		if (subject && key === 'more_by_author') {
			return t('discover.rowAbout.more_by_author', { name: subject });
		}
		if (subject && key === 'more_with_narrator') {
			return t('discover.rowAbout.more_with_narrator', { name: subject });
		}
		return t(`discover.row.${key}`);
	}

	function loadRow(key: DiscoverRowKey, wanted: Language): Promise<DiscoverRowItems> {
		const id = `${key}:${wanted}`;
		let found = loaded.get(id);
		if (!found) {
			found = getRow(key, wanted).then((row) => {
				subjects[key] = row.subject ?? undefined;
				// One reactive copy for all who show the row: a book requested at the top shows as
				// requested in its row too, and the other way round.
				const shared = $state(row);
				return shared;
			});
			found.catch(() => loaded.delete(id));
			loaded.set(id, found);
		}
		return found;
	}
</script>

<svelte:head>
	<title>{t('discover.title')} · AudioARR</title>
</svelte:head>

<!-- The language beside the heading, at the top: the field follows right under the heading. -->
<header class="flex items-start justify-between gap-3">
	<h1
		bind:this={heading}
		tabindex="-1"
		class="min-w-0 title-page focus:outline-none desktop:max-w-[14ch]"
	>
		{t('portal.search.heading')}
	</h1>
	<div class="flex shrink-0 items-center gap-2">
		<!-- The other look of this page: the bookshelf (also in the profile). -->
		<button
			type="button"
			onclick={() => (look.current = 'shelf')}
			title={t('shelf.switchShelf')}
			class="grid size-9 place-items-center rounded-md text-fg-muted hover:bg-surface-sunken hover:text-fg"
		>
			<LibraryBig class="size-5" aria-hidden="true" />
			<span class="sr-only">{t('shelf.switchShelf')}</span>
		</button>
		{#if language}<LanguageFilter value={language} onchange={choose} />{/if}
		{#if admin}
			<button
				type="button"
				onclick={() => (editing = !editing)}
				aria-expanded={editing}
				class="inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				<Settings2 class="size-4" aria-hidden="true" />
				<span class="hidden sm:inline">{t('discover.rows.edit')}</span>
			</button>
		{/if}
	</div>
</header>

<div data-tour="search" class="mt-4 desktop:mt-4.5">
	<SearchField bind:value={typed} oninput={typing} />
</div>

{#if query}
	<div bind:this={results} aria-busy={!settled && !searchProblem}>
		{#if searchProblem && !settled}
			<div class="mt-7.5 grid justify-items-start gap-3" role="alert">
				<p>{searchProblem}</p>
				<button
					type="button"
					onclick={() => attempt++}
					class="inline-flex min-h-button-sm items-center rounded-button border border-border px-4 font-bold text-fg"
				>
					{t('portal.book.retry')}
				</button>
			</div>
		{:else if found}
			<SearchResults
				query={found.query}
				hits={found.hits}
				{language}
				{suggestion}
				onsuggest={takeSuggestion}
				onback={backToStart}
			/>
		{:else}
			<p class="mt-7.5 text-fg-muted">{t('discover.search.searching')}</p>
		{/if}
	</div>
{/if}

<!-- The start blocks stay while a search runs, out of sight: they come back as they were. -->
<div hidden={query !== ''}>
	<div class="mt-8 grid gap-8">
		<Circles />

		{#if editing}
			<RowEditor
				onsaved={() => {
					editing = false;
					void loadRows();
				}}
				oncancel={() => (editing = false)}
			/>
		{/if}

		{#if problem}
			<div class="grid justify-items-start gap-3" role="alert">
				<p class="text-danger">{problem}</p>
				<button
					type="button"
					onclick={loadRows}
					class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
				>
					{t('common.retry')}
				</button>
			</div>
		{:else if rows === null || language === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if rows.length === 0}
			<p class="text-fg-muted">{t('discover.noRows')}</p>
		{:else}
			{@const wanted = language}
			<Featured rows={rows.map((row) => row.key)} load={(key) => loadRow(key, wanted)} />
			{#each rows as row (row.key)}
				{@const key = row.key}
				{#if key === 'ai_recommendations'}
					<AiRecommendationRow language={wanted} first={() => loadRow(key, wanted)} />
				{:else if key === 'continue_listening'}
					<ContinueListening
						title={rowTitle(key, subjects[key])}
						load={() => loadRow(key, wanted).then((found) => found.items)}
					/>
				{:else if key === 'recent_requests'}
					<RequestCards
						title={rowTitle(key, subjects[key])}
						load={() => loadRow(key, wanted).then((found) => found.items)}
					/>
				{:else}
					<CoverRow
						title={rowTitle(key, subjects[key])}
						load={() => loadRow(key, wanted).then((found) => found.items)}
					/>
				{/if}
			{/each}
		{/if}
	</div>
</div>
