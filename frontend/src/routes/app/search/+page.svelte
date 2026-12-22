<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import {
		searchCatalog,
		searchSeries,
		type CatalogHit,
		type Language,
		type SeriesHit
	} from '#lib/api/catalog.ts';
	import { searchPeople, type Person } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import CoverGrid from '#lib/discover/CoverGrid.svelte';
	import FavoriteNarrators from '#lib/discover/FavoriteNarrators.svelte';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import { defaultLanguage, languageParam } from '#lib/discover/language.ts';
	import { authorHref, narratorHref, seriesHref } from '#lib/discover/links.ts';
	import SearchBox from '#lib/discover/SearchBox.svelte';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import { Library, Mic, UserRound } from '@lucide/svelte';

	// Search of the request app (AP-170, AP-176): books, series, authors or narrators, the
	// query, kind and language in the address so that "back" comes here again.
	const modes = [
		{ value: 'books', label: 'discover.search.books' },
		{ value: 'series', label: 'discover.search.series' },
		{ value: 'authors', label: 'discover.search.authors' },
		{ value: 'narrators', label: 'discover.search.narrators' }
	] as const satisfies readonly { value: string; label: MessageKey }[];
	type Mode = (typeof modes)[number]['value'];

	function modeOf(value: string | null): Mode {
		return modes.find((mode) => mode.value === value)?.value ?? 'books';
	}

	const query = $derived(page.url.searchParams.get('q')?.trim() ?? '');
	const mode = $derived(modeOf(page.url.searchParams.get('mode')));

	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	type Found =
		| { mode: 'books'; hits: CatalogHit[] }
		| { mode: 'series'; hits: SeriesHit[] }
		| { mode: 'authors' | 'narrators'; hits: Person[] };

	let found = $state<Found | null>(null);
	let searching = $state(false);
	let problem = $state<string | null>(null);

	async function run(wanted: Mode, text: string, filter: Language): Promise<Found> {
		if (wanted === 'books') return { mode: wanted, hits: await searchCatalog(text, filter) };
		if (wanted === 'series') return { mode: wanted, hits: await searchSeries(text, filter) };
		const kind = wanted === 'authors' ? 'author' : 'narrator';
		return { mode: wanted, hits: await searchPeople(text, kind, filter) };
	}

	$effect(() => {
		const wanted = mode;
		const text = query;
		const filter = language;
		found = null;
		problem = null;
		if (text.length < 2 || filter === null) return;
		let current = true;
		searching = true;
		run(wanted, text, filter)
			.then(
				(result) => {
					if (current) found = result;
				},
				(cause: unknown) => {
					if (current) problem = problemOf(cause).message ?? t('error.network');
				}
			)
			.finally(() => {
				if (current) searching = false;
			});
		return () => {
			current = false;
		};
	});

	async function navigate(changes: {
		q?: string;
		mode?: Mode;
		language?: Language;
	}): Promise<void> {
		const params = new URLSearchParams({
			...Object.fromEntries(page.url.searchParams),
			...changes
		});
		await goto(resolve(`/app/search?${params}`), {
			replace: changes.q === undefined,
			reset: false
		});
	}

	const fallback = $derived(
		found?.mode === 'books' && found.hits.some((hit) => hit.source === 'audiobookshelf')
	);
</script>

<PageHeader title={t('discover.search.title')}>
	{#snippet actions()}
		{#if language}
			<LanguageFilter value={language} onchange={(next) => void navigate({ language: next })} />
		{/if}
	{/snippet}
</PageHeader>

<div class="grid gap-5">
	<div class="grid gap-5" data-tour="search">
		<SearchBox value={query} onsearch={(q) => void navigate({ q })} />

		<div
			role="radiogroup"
			aria-label={t('discover.search.mode')}
			class="flex flex-wrap gap-1 text-sm"
		>
			{#each modes as choice (choice.value)}
				<button
					type="button"
					role="radio"
					aria-checked={mode === choice.value}
					onclick={() => void navigate({ mode: choice.value })}
					class={[
						'rounded-full border px-3 py-1 font-medium',
						mode === choice.value
							? 'border-accent bg-accent-soft text-fg'
							: 'border-border text-fg-muted hover:text-fg'
					]}
				>
					{t(choice.label)}
				</button>
			{/each}
		</div>
	</div>

	{#if query.length < 2}
		<p class="text-sm text-fg-muted">{t('discover.search.hint')}</p>
		{#if mode === 'narrators'}<FavoriteNarrators />{/if}
	{:else if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if searching || !found}
		<p class="text-fg-muted" aria-live="polite">{t('discover.search.searching')}</p>
	{:else if found.hits.length === 0}
		<p class="text-fg-muted">{t('discover.search.none', { query })}</p>
	{:else if found.mode === 'books'}
		{#if fallback}<p class="text-sm text-warn">{t('discover.search.fallback')}</p>{/if}
		<CoverGrid hits={found.hits} />
	{:else if found.mode === 'series'}
		<ul class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
			{#each found.hits as hit (hit.asin)}
				<li>
					<a
						href={seriesHref(hit.asin, hit.language)}
						class="flex gap-3 rounded-lg border border-border bg-surface-raised p-3 hover:bg-surface-sunken"
					>
						<Cover url={hit.cover_url} />
						<span class="grid min-w-0 content-start gap-0.5 text-sm">
							<span class="font-medium">
								<LanguageBadge language={hit.language} />
								{hit.name}
							</span>
							{#if hit.authors.length > 0}
								<span class="truncate text-fg-muted">{hit.authors.join(', ')}</span>
							{/if}
							{#if hit.volumes !== null}
								<span class="text-xs text-fg-muted">
									{t('discover.seriesHit.volumes', { count: hit.volumes })}
								</span>
							{/if}
							{#if hit.wish}
								{@const standing = portalState(
									{ status: hit.wish.status, asksYou: wishAsks(hit.wish) },
									i18n.locale
								)}
								<span class="flex flex-wrap items-center gap-x-2 text-xs text-fg-muted">
									{t('discover.seriesHit.requested')}
									{#if standing}<StateWord {standing} class="text-fg" />{/if}
								</span>
							{/if}
						</span>
					</a>
				</li>
			{/each}
		</ul>
	{:else}
		{@const narrators = found.mode === 'narrators'}
		<ul class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
			{#each found.hits as person (person.name)}
				<li>
					<a
						href={narrators
							? narratorHref(person.name, language)
							: authorHref(person.name, language)}
						class="flex items-center gap-3 rounded-lg border border-border bg-surface-raised p-3 hover:bg-surface-sunken"
					>
						{#if person.cover_url}
							<Cover url={person.cover_url} size="sm" />
						{:else if narrators}
							<Mic class="size-10 text-fg-muted" aria-hidden="true" />
						{:else}
							<UserRound class="size-10 text-fg-muted" aria-hidden="true" />
						{/if}
						<span class="grid min-w-0 gap-0.5 text-sm">
							<span class="truncate font-medium">{person.name}</span>
							<span class="inline-flex items-center gap-1 text-xs text-fg-muted">
								<Library class="size-3.5" aria-hidden="true" />
								{t(person.complete ? 'discover.person.books' : 'discover.person.hits', {
									count: person.books
								})}
							</span>
						</span>
					</a>
				</li>
			{/each}
		</ul>
	{/if}
</div>
