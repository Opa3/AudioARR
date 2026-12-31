<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import { searchOtherSources, type BookHit, type OtherSources } from '#lib/api/ownBooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import { onMount } from 'svelte';

	let {
		query,
		language,
		expected,
		automatic,
		onpick
	}: {
		query: string;
		language: Language | null;
		/** The language of the folder; a hit in another one is marked. */
		expected: Language | null;
		/** Ask at once: Audible did not show the book. Otherwise a button asks. */
		automatic: boolean;
		/** The person takes this hit. */
		onpick: (hit: BookHit) => void;
	} = $props();

	let busy = $state(false);
	let found = $state<OtherSources | null>(null);
	let problem = $state<string | null>(null);

	async function ask(): Promise<void> {
		busy = true;
		problem = null;
		try {
			found = await searchOtherSources(query, language);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	onMount(() => {
		if (automatic) void ask();
	});
</script>

{#if busy}
	<p class="text-sm text-fg-muted" role="status">{t('ownBook.other.busy')}</p>
{:else if found === null}
	<div>
		<button
			type="button"
			onclick={ask}
			class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken"
		>
			{t('ownBook.other.search')}
		</button>
	</div>
{:else}
	{#if found.hits.length === 0}
		<p class="text-sm text-fg-muted">{t('ownBook.other.none', { query })}</p>
	{:else}
		<p class="text-sm font-medium">{t('ownBook.other.title')}</p>
		<ul class="grid gap-1.5">
			{#each found.hits as hit, index (index)}
				<li class="flex items-center gap-3 rounded-md border border-border bg-surface px-3 py-2">
					<Cover url={hit.cover_url} size="sm" />
					<div class="grid min-w-0 flex-1 gap-0.5 text-sm">
						<p class="font-medium">
							<LanguageBadge language={hit.language} {expected} />
							{hit.title}
						</p>
						<p class="text-fg-muted">
							{hit.authors.join(', ')}
							{#if hit.series}
								· {hit.position
									? t('edition.seriesVolume', { series: hit.series, position: hit.position })
									: hit.series}
							{/if}
							{#if hit.year}· {hit.year}{/if}
							· {t(`ownBook.source.${hit.source}`)}
						</p>
					</div>
					<button
						type="button"
						onclick={() => onpick(hit)}
						class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken"
					>
						{t('ownBook.other.use')}
					</button>
				</li>
			{/each}
		</ul>
	{/if}
	{#each found.problems as text (text)}
		<p class="text-sm text-warn">{text}</p>
	{/each}
{/if}
{#if problem}
	<p class="text-sm text-danger" role="alert">{problem}</p>
{/if}
