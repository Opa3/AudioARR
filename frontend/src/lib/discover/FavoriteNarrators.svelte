<script lang="ts">
	import { listFavoriteNarrators, unfollowNarrator } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Mic, X } from '@lucide/svelte';
	import { narratorHref } from './links.ts';

	/** The narrators the caller follows (AP-176), for the profile. Follow on a narrator's page. */
	let names = $state<string[] | null>(null);
	let problem = $state<string | null>(null);

	$effect(() => {
		listFavoriteNarrators().then(
			(found) => (names = found),
			(cause: unknown) => (problem = problemOf(cause).message ?? t('error.network'))
		);
	});

	async function remove(name: string): Promise<void> {
		problem = null;
		try {
			await unfollowNarrator(name);
			names = names?.filter((other) => other !== name) ?? null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}
</script>

<section class="grid gap-2" aria-labelledby="favorite-narrators">
	<h2 id="favorite-narrators" class="font-semibold">{t('discover.favorites.title')}</h2>
	{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
	{#if names === null}
		<p class="text-sm text-fg-muted">{t('common.loading')}</p>
	{:else if names.length === 0}
		<p class="text-sm text-fg-muted">{t('discover.favorites.none')}</p>
	{:else}
		<ul class="flex flex-wrap gap-2">
			{#each names as name (name)}
				<li
					class="inline-flex items-center gap-1 rounded-full border border-border bg-surface-raised py-0.5 pr-1 pl-3 text-sm"
				>
					<Mic class="size-3.5 text-fg-muted" aria-hidden="true" />
					<a href={narratorHref(name)} class="hover:underline">{name}</a>
					<button
						type="button"
						onclick={() => void remove(name)}
						class="rounded-full p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg"
						aria-label={t('discover.favorites.remove', { name })}
					>
						<X class="size-3.5" aria-hidden="true" />
					</button>
				</li>
			{/each}
		</ul>
	{/if}
</section>
