<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import {
		dismissAiRecommendation,
		getRow,
		renewAiRecommendations,
		undoDismissAiRecommendation,
		type AiRowState,
		type DiscoverHit,
		type DiscoverRowItems
	} from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import { ChevronLeft, ChevronRight, RefreshCw, Sparkles, X } from '@lucide/svelte';
	import CoverTile from './CoverTile.svelte';

	/**
	 * The row "Für dich von der KI" (UP-27, docs/entdecken.md): suggestions of the language model
	 * with a reason under each cover, which opens the book like every cover. The backend makes
	 * new ones in the background; while it does, the row asks again every few seconds.
	 */
	let {
		language,
		first
	}: {
		language: Language;
		/** The first answer, where the page asked for the row already (docs/entdecken.md). */
		first?: () => Promise<DiscoverRowItems>;
	} = $props();

	const POLL_MS = 5000;
	const MAX_POLLS = 120;

	let items = $state<DiscoverHit[] | null>(null);
	let ai = $state<AiRowState | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state(false);
	/** Hidden in this visit, so "Rückgängig" can bring them back. */
	let hidden = $state<Record<string, boolean>>({});
	/** Reasons shown in full. */
	let expanded = $state<Record<string, boolean>>({});
	/** What went wrong with hiding a suggestion or bringing it back, by ASIN. */
	let problems = $state<Record<string, string>>({});
	let scroller = $state<HTMLDivElement | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let polls = 0;
	let generation = 0;

	function stopPolling(): void {
		if (timer !== undefined) clearTimeout(timer);
		timer = undefined;
	}

	async function load(current: number, opening = false): Promise<void> {
		try {
			const found = await (opening && first ? first() : getRow('ai_recommendations', language));
			if (current !== generation) return;
			items = found.items;
			ai = found.ai ?? null;
			problem = null;
			stopPolling();
			if (ai?.pending && polls < MAX_POLLS) {
				polls += 1;
				timer = setTimeout(() => void load(current), POLL_MS);
			}
		} catch (cause) {
			if (current === generation) problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void language;
		generation += 1;
		const current = generation;
		items = null;
		ai = null;
		hidden = {};
		expanded = {};
		problems = {};
		polls = 0;
		void load(current, true);
		return () => {
			generation += 1;
			stopPolling();
		};
	});

	async function renew(): Promise<void> {
		busy = true;
		problem = null;
		try {
			ai = await renewAiRecommendations(language);
			polls = 0;
			stopPolling();
			const current = generation;
			timer = setTimeout(() => void load(current), POLL_MS);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function dismiss(hit: DiscoverHit): Promise<void> {
		delete problems[hit.asin];
		try {
			await dismissAiRecommendation(hit.asin);
			hidden[hit.asin] = true;
		} catch (cause) {
			problems[hit.asin] = problemOf(cause).message ?? t('error.network');
		}
	}

	async function undo(hit: DiscoverHit): Promise<void> {
		delete problems[hit.asin];
		try {
			await undoDismissAiRecommendation(hit.asin);
			delete hidden[hit.asin];
		} catch (cause) {
			problems[hit.asin] = problemOf(cause).message ?? t('error.network');
		}
	}

	function scroll(direction: number): void {
		scroller?.scrollBy({
			left: direction * scroller.clientWidth * 0.8,
			behavior: scrollBehavior()
		});
	}

	const title = $derived(t('discover.row.ai_recommendations'));
	const renewTitle = $derived(
		ai && ai.runs_left > 0
			? t('discover.ai.renewHelp', { count: ai.runs_left })
			: t('discover.ai.noRunsLeft')
	);
</script>

<section class="grid grid-cols-1 gap-3.5" aria-label={title} data-tour="row">
	<header class="flex items-center justify-between gap-3">
		<div class="flex min-w-0 items-baseline gap-2">
			<h2 class="flex items-center gap-2 title-section">
				<Sparkles class="size-4.5 shrink-0 text-fg-muted" aria-hidden="true" />
				{title}
			</h2>
			{#if ai?.made_at}
				<span class="hidden truncate text-xs text-fg-muted sm:inline">
					{t('discover.ai.made', { when: formatRelative(ai.made_at, i18n.locale) })}
				</span>
			{/if}
		</div>
		<div class="flex items-center gap-1.5">
			{#if ai}
				<button
					type="button"
					onclick={renew}
					disabled={busy || ai.pending || ai.runs_left <= 0}
					title={renewTitle}
					class="inline-flex h-7.5 items-center gap-1.5 rounded-md px-2 text-sm text-fg-muted hover:bg-surface-hover hover:text-fg disabled:opacity-50 disabled:hover:bg-transparent"
				>
					<!-- While new ones come the button rests and the row says so in words. -->
					<RefreshCw class="size-4" aria-hidden="true" />
					<span class="hidden sm:inline">{t('discover.ai.renew')}</span>
					<span class="sr-only sm:hidden">{t('discover.ai.renew')}</span>
				</button>
			{/if}
			{#if items && items.length > 3}
				<button
					type="button"
					onclick={() => scroll(-1)}
					class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
					aria-label={t('discover.scrollBack')}
				>
					<ChevronLeft class="size-4" aria-hidden="true" />
				</button>
				<button
					type="button"
					onclick={() => scroll(1)}
					class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
					aria-label={t('discover.scrollOn')}
				>
					<ChevronRight class="size-4" aria-hidden="true" />
				</button>
			{/if}
		</div>
	</header>

	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
	{#if ai?.pending && items && items.length > 0}
		<p class="text-sm text-fg-muted" role="status">{t('discover.ai.pendingWithItems')}</p>
	{:else if ai?.error}
		<p class="text-sm text-fg-muted" role="status">
			{t('discover.ai.failed', { error: ai.error })}
		</p>
	{/if}

	{#if items === null || (items.length === 0 && ai?.pending)}
		<div class="flex gap-4 overflow-hidden" aria-busy="true">
			{#each [0, 1, 2, 3, 4, 5, 6] as index (index)}
				<div class="aspect-square w-36 shrink-0 rounded-md bg-surface-sunken sm:w-42"></div>
			{/each}
		</div>
		<p class="text-sm text-fg-muted" role="status">
			{items === null ? t('common.loading') : t('discover.ai.pending')}
		</p>
	{:else if items.length === 0}
		{#if !ai?.error}<p class="text-sm text-fg-muted">{t('discover.ai.none')}</p>{/if}
	{:else}
		<div
			bind:this={scroller}
			class="-mx-1.5 -mt-1.5 flex snap-x scroll-px-1.5 gap-4 overflow-x-auto px-1.5 pt-1.5 pb-2"
		>
			{#each items as hit (hit.asin)}
				<div class="grid w-36 shrink-0 snap-start grid-cols-1 content-start gap-1.5 sm:w-42">
					{#if hidden[hit.asin]}
						<div
							class="grid aspect-square place-content-center gap-2 rounded-md border border-dashed border-border p-3 text-center text-xs text-fg-muted"
						>
							<span class="line-clamp-3">{t('discover.ai.dismissed', { title: hit.title })}</span>
							<button
								type="button"
								onclick={() => void undo(hit)}
								class="justify-self-center rounded-md px-2 py-1 font-semibold text-fg hover:bg-surface-hover"
							>
								{t('discover.ai.undo')}
							</button>
						</div>
					{:else}
						<CoverTile {hit} wide />
						{#if hit.reason}
							<button
								type="button"
								onclick={() => (expanded[hit.asin] = !expanded[hit.asin])}
								aria-expanded={expanded[hit.asin] ?? false}
								title={t('discover.ai.why')}
								class="text-left text-xs text-fg-muted hover:text-fg"
							>
								<span class={expanded[hit.asin] ? '' : 'line-clamp-3'}>{hit.reason}</span>
							</button>
						{/if}
						<button
							type="button"
							onclick={() => void dismiss(hit)}
							aria-label={`${t('discover.ai.dismiss')}: ${hit.title}`}
							class="inline-flex items-center gap-1 justify-self-start text-xs text-fg-muted hover:text-fg"
						>
							<X class="size-3.5" aria-hidden="true" />
							{t('discover.ai.dismiss')}
						</button>
					{/if}
					{#if problems[hit.asin]}
						<p class="text-xs font-semibold" role="alert">{problems[hit.asin]}</p>
					{/if}
				</div>
			{/each}
		</div>
	{/if}
</section>
