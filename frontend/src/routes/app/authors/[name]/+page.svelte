<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import type { Language } from '#lib/api/catalog.ts';
	import { getAuthorPage, type AuthorPage } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import BackLink from '#lib/discover/BackLink.svelte';
	import CoverGrid from '#lib/discover/CoverGrid.svelte';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import { defaultLanguage, languageParam } from '#lib/discover/language.ts';
	import { authorHref, seriesHref } from '#lib/discover/links.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ChevronRight } from '@lucide/svelte';

	// Every book of an author in one language (AP-171): series first, then standalone titles.
	const name = $derived(page.params.name ?? '');

	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	let data = $state<AuthorPage | null>(null);
	let problem = $state<string | null>(null);

	async function load(wanted: string, filter: Language): Promise<void> {
		problem = null;
		try {
			const found = await getAuthorPage(wanted, filter);
			if (wanted === name && filter === language) data = found;
		} catch (cause) {
			if (wanted === name) problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		const wanted = name;
		const filter = language;
		data = null;
		if (filter) void load(wanted, filter);
	});

	async function choose(next: Language): Promise<void> {
		await goto(authorHref(name, next), { replace: true, reset: false });
	}
</script>

<BackLink />

<PageHeader title={data?.name ?? name}>
	{#snippet actions()}
		{#if language}<LanguageFilter value={language} onchange={choose} />{/if}
	{/snippet}
</PageHeader>

{#if problem}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{problem}</p>
		<button
			type="button"
			onclick={() => language && void load(name, language)}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if !data}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else if data.series.length === 0 && data.standalone.length === 0}
	<p class="text-fg-muted">{t('discover.author.none', { name: data.name })}</p>
{:else}
	<div class="grid gap-10">
		{#if data.series.length > 0}
			<section class="grid gap-6" aria-labelledby="author-series">
				<h2 id="author-series" class="title-section">{t('discover.author.series')}</h2>
				{#each data.series as series (series.asin ?? series.name)}
					<section class="grid gap-3" aria-label={series.name}>
						<header class="flex flex-wrap items-baseline justify-between gap-2">
							<h3 class="text-lg font-medium">{series.name}</h3>
							{#if series.asin}
								<a
									href={seriesHref(series.asin, data.language)}
									class="inline-flex items-center gap-0.5 text-sm link"
								>
									{t('discover.author.toSeries')}
									<ChevronRight class="size-4" aria-hidden="true" />
								</a>
							{/if}
						</header>
						<CoverGrid hits={series.books} positions />
					</section>
				{/each}
			</section>
		{/if}
		{#if data.standalone.length > 0}
			<section class="grid gap-3" aria-labelledby="author-standalone">
				<h2 id="author-standalone" class="title-section">
					{t('discover.author.standalone')}
				</h2>
				<CoverGrid hits={data.standalone} />
			</section>
		{/if}
		{#if !data.complete}
			<p class="text-sm text-fg-muted">{t('discover.author.partial')}</p>
		{/if}
	</div>
{/if}
