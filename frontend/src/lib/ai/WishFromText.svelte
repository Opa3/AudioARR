<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		askWishIntent,
		getAiTask,
		getAiUsage,
		isRunning,
		type AiTask,
		type WishSuggestion
	} from '#lib/api/ai.ts';
	import {
		getSeriesPreview,
		searchCatalog,
		type CatalogHit,
		type Language
	} from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import CatalogHitCard from '#lib/wishes/CatalogHitCard.svelte';
	import { Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';
	import { chooseVolumes, volumesOf, type Volume } from './wishText';

	let {
		language = null,
		onwished
	}: {
		/** Language to assume when the text names none. */
		language?: Language | null;
		/** Something was wished. */
		onwished: () => void;
	} = $props();

	const POLL_MS = 2000;
	const MAX_HITS = 5;

	let configured = $state(false);
	let text = $state('');
	let task = $state<AiTask<WishSuggestion> | null>(null);
	let problem = $state<string | null>(null);
	let seriesIndex = $state(0);
	let chosen = $state<Volume[] | null>(null);
	let hits = $state<CatalogHit[] | null>(null);
	let loading = $state(false);
	let wishing = $state<string | null>(null);
	let hitProblems = $state<Record<string, string>>({});
	let timer: ReturnType<typeof setTimeout> | undefined;

	const running = $derived(task !== null && isRunning(task));
	const suggestion = $derived(task?.ok ? task.value : null);
	const series = $derived(suggestion?.series[seriesIndex] ?? null);

	onMount(async () => {
		try {
			configured = (await getAiUsage()).configured;
		} catch {
			configured = false;
		}
	});
	onDestroy(() => clearTimeout(timer));

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const words = text.trim();
		if (words.length < 3 || running) return;
		problem = null;
		chosen = null;
		hits = null;
		seriesIndex = 0;
		try {
			follow(await askWishIntent(words, language));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	function follow(next: AiTask<WishSuggestion>): void {
		task = next;
		clearTimeout(timer);
		if (isRunning(next)) {
			timer = setTimeout(async () => {
				try {
					follow(await getAiTask<WishSuggestion>(next.id));
				} catch (cause) {
					problem = problemOf(cause).message ?? t('error.network');
				}
			}, POLL_MS);
			return;
		}
		if (next.ok && next.value) void show(next.value);
	}

	/** Load what the suggestion points to, with the current library. */
	async function show(value: WishSuggestion): Promise<void> {
		loading = true;
		chosen = null;
		hits = null;
		hitProblems = {};
		try {
			const choice = value.series[seriesIndex];
			if (value.kind === 'series' && choice) {
				const preview = await getSeriesPreview(choice.asin, value.language ?? choice.language);
				chosen = chooseVolumes(
					volumesOf(preview.volumes, choice.asin),
					value.volumes,
					value.positions,
					value.count
				);
			} else if (value.query) {
				hits = (await searchCatalog(value.query, value.language)).slice(0, MAX_HITS);
			}
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loading = false;
		}
	}

	async function otherSeries(index: number): Promise<void> {
		seriesIndex = index;
		if (suggestion) await show(suggestion);
	}

	async function wish(hit: CatalogHit, pin: boolean): Promise<boolean> {
		wishing = hit.asin;
		delete hitProblems[hit.asin];
		try {
			const created = await createWish({ edition_asin: hit.asin, pin_edition: pin });
			hit.wish = { id: created.id, status: created.status };
			return true;
		} catch (cause) {
			hitProblems[hit.asin] = problemOf(cause).message ?? t('error.network');
			return false;
		} finally {
			wishing = null;
		}
	}

	async function wishOne(hit: CatalogHit, pin: boolean): Promise<void> {
		if (await wish(hit, pin)) onwished();
	}

	async function wishAll(): Promise<void> {
		const open = (chosen ?? []).filter((volume) => volume.hit.wish === null);
		let any = false;
		for (const volume of open) any = (await wish(volume.hit, false)) || any;
		if (any) onwished();
	}

	const openCount = $derived(chosen?.filter((volume) => volume.hit.wish === null).length ?? 0);
</script>

{#if configured}
	<section
		class="grid gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3"
		aria-labelledby="wish-text-title"
	>
		<div>
			<h2 id="wish-text-title" class="font-semibold">{t('ai.wishText.title')}</h2>
			<p class="text-sm text-fg-muted">{t('ai.wishText.description')}</p>
		</div>
		<form onsubmit={submit} class="flex flex-wrap gap-2">
			<label class="sr-only" for="wish-text">{t('ai.wishText.title')}</label>
			<input
				id="wish-text"
				type="text"
				bind:value={text}
				minlength="3"
				maxlength="500"
				placeholder={t('ai.wishText.placeholder')}
				autocomplete="off"
				class="min-w-0 flex-1 basis-64 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
			/>
			<button
				type="submit"
				disabled={running || text.trim().length < 3}
				class="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				<Sparkles class="size-4" aria-hidden="true" />
				{t('ai.wishText.submit')}
			</button>
		</form>

		<div class="grid gap-2" aria-live="polite">
			{#if running}
				<p class="text-sm text-fg-muted">{t('ai.wishText.running')}</p>
			{:else if task && task.ok === false}
				<p class="text-sm text-danger" role="alert">{task.error}</p>
			{:else if suggestion}
				<p class="text-sm">{t('ai.wishText.understood', { text: suggestion.understood })}</p>
				{#if suggestion.kind === 'unclear'}
					<p class="text-sm text-fg-muted">{t('ai.wishText.unclear')}</p>
				{:else if series}
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
						<span class="font-medium">{series.name}</span>
						{#if series.authors.length > 0}
							<span class="text-fg-muted">{series.authors.join(', ')}</span>
						{/if}
						<a href={resolve('/wishes/series/[asin]', { asin: series.asin })} class="link">
							{t('ai.wishText.openSeries')}
						</a>
						{#each suggestion.series as other, index (other.asin)}
							{#if index !== seriesIndex}
								<button
									type="button"
									onclick={() => otherSeries(index)}
									class="text-fg-muted hover:text-fg hover:underline"
								>
									{t('ai.wishText.otherSeries', { name: other.name })}
								</button>
							{/if}
						{/each}
					</div>
				{/if}
			{/if}
			{#if problem}
				<p class="text-sm text-danger" role="alert">{problem}</p>
			{/if}
		</div>

		{#if loading}
			<p class="text-sm text-fg-muted">{t('common.loading')}</p>
		{:else if chosen}
			{#if chosen.length === 0}
				<p class="text-sm text-fg-muted">{t('ai.wishText.nothingLeft')}</p>
			{:else}
				<div>
					<button
						type="button"
						onclick={wishAll}
						disabled={wishing !== null || openCount === 0}
						class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
					>
						{t('ai.wishText.wishAll', { count: openCount })}
					</button>
				</div>
				<div class="divide-y divide-border rounded-lg border border-border">
					{#each chosen as volume (volume.hit.asin)}
						<CatalogHitCard
							hit={volume.hit}
							position={String(volume.position)}
							seriesLinks={false}
							busy={wishing === volume.hit.asin}
							problem={hitProblems[volume.hit.asin] ?? null}
							onwish={(pin) => wishOne(volume.hit, pin)}
						/>
					{/each}
				</div>
			{/if}
		{:else if hits}
			{#if hits.length === 0}
				<p class="text-sm text-fg-muted">
					{t('catalog.noHits', { query: suggestion?.query ?? '' })}
				</p>
			{:else}
				<div class="divide-y divide-border rounded-lg border border-border">
					{#each hits as hit (hit.asin)}
						<CatalogHitCard
							{hit}
							busy={wishing === hit.asin}
							problem={hitProblems[hit.asin] ?? null}
							onwish={(pin) => wishOne(hit, pin)}
						/>
					{/each}
				</div>
			{/if}
		{/if}
	</section>
{/if}
