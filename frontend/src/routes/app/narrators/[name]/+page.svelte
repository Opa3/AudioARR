<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import type { Language } from '#lib/api/catalog.ts';
	import {
		followNarrator,
		getNarratorPage,
		unfollowNarrator,
		type NarratorPage
	} from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import BackLink from '#lib/discover/BackLink.svelte';
	import CoverGrid from '#lib/discover/CoverGrid.svelte';
	import LanguageFilter from '#lib/discover/LanguageFilter.svelte';
	import { defaultLanguage, languageParam } from '#lib/discover/language.ts';
	import { narratorHref } from '#lib/discover/links.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Heart } from '@lucide/svelte';

	// Everything a narrator reads in one language, newest first, and following them (AP-176).
	const name = $derived(page.params.name ?? '');

	let preferred = $state<Language | null>(null);
	$effect(() => {
		void defaultLanguage().then((language) => (preferred = language));
	});
	const language = $derived(languageParam(page.url) ?? preferred);

	let data = $state<NarratorPage | null>(null);
	let problem = $state<string | null>(null);
	let following = $state(false);
	let followProblem = $state<string | null>(null);

	async function load(wanted: string, filter: Language): Promise<void> {
		problem = null;
		try {
			const found = await getNarratorPage(wanted, filter);
			if (wanted === name && filter === language) data = found;
		} catch (cause) {
			if (wanted === name) problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		const wanted = name;
		const filter = language;
		data = null;
		followProblem = null;
		if (filter) void load(wanted, filter);
	});

	async function choose(next: Language): Promise<void> {
		await goto(narratorHref(name, next), { replace: true, reset: false });
	}

	async function toggle(): Promise<void> {
		if (!data) return;
		following = true;
		followProblem = null;
		try {
			if (data.favorite) await unfollowNarrator(data.name);
			else await followNarrator(data.name);
			data.favorite = !data.favorite;
		} catch (cause) {
			followProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			following = false;
		}
	}
</script>

<BackLink />

<PageHeader title={data?.name ?? name}>
	{#snippet badge()}
		<span class="text-base font-normal text-fg-muted">{t('discover.narrator.label')}</span>
	{/snippet}
	{#snippet actions()}
		{#if data}
			<button
				type="button"
				onclick={toggle}
				disabled={following}
				aria-pressed={data.favorite}
				title={t('discover.narrator.followHelp')}
				class={[
					'inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium disabled:opacity-50',
					data.favorite
						? 'border-accent bg-accent-soft text-fg'
						: 'border-border text-fg-muted hover:text-fg'
				]}
			>
				<Heart
					class={`size-4 ${data.favorite ? 'fill-current text-accent' : ''}`}
					aria-hidden="true"
				/>
				{t(data.favorite ? 'discover.narrator.unfollow' : 'discover.narrator.follow')}
			</button>
		{/if}
		{#if language}<LanguageFilter value={language} onchange={choose} />{/if}
	{/snippet}
</PageHeader>

{#if followProblem}<p class="mb-4 text-sm text-danger" role="alert">{followProblem}</p>{/if}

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
{:else if data.books.length === 0}
	<p class="text-fg-muted">{t('discover.narrator.none', { name: data.name })}</p>
{:else}
	<p class="mb-4 text-sm text-fg-muted">{t('discover.narrator.followHelp')}</p>
	<CoverGrid hits={data.books} />
{/if}
