<script lang="ts">
	import {
		askChapterNames,
		getAiTask,
		getAiUsage,
		isRunning,
		lastChapterNames,
		type AiTask,
		type ChapterNamesAdvice,
		type ChapterSuggestion
	} from '#lib/api/ai.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink, Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';
	import { confidenceLabel } from './advice';
	import { hostOf } from './metadata';

	let {
		conversionId,
		chapterCount,
		onapply
	}: {
		conversionId: number;
		/** Chapters in the editor now; a suggestion for another count no longer fits. */
		chapterCount: number;
		/** Put the suggestions into the editor fields. Nothing is saved here. */
		onapply: (suggestions: ChapterSuggestion[]) => void;
	} = $props();

	const POLL_MS = 3000;

	let configured = $state(false);
	let task = $state<AiTask<ChapterNamesAdvice> | null>(null);
	let problem = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;

	const running = $derived(task !== null && isRunning(task));
	const advice = $derived(task?.ok ? task.value : null);
	const fits = $derived(advice !== null && advice.chapter_count === chapterCount);

	function show(next: AiTask<ChapterNamesAdvice>): void {
		task = next;
		clearTimeout(timer);
		if (isRunning(next)) timer = setTimeout(poll, POLL_MS);
	}

	async function poll(): Promise<void> {
		if (!task) return;
		try {
			show(await getAiTask<ChapterNamesAdvice>(task.id));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function ask(): Promise<void> {
		problem = null;
		try {
			show(await askChapterNames(conversionId));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(async () => {
		try {
			configured = (await getAiUsage()).configured;
			if (!configured) return;
			const last = await lastChapterNames(conversionId);
			if (last) show(last);
		} catch {
			// Without AI the editor works as before.
			configured = false;
		}
	});

	onDestroy(() => clearTimeout(timer));
</script>

{#if configured}
	<div class="grid gap-1.5 rounded-md border border-border bg-surface-raised px-3 py-2">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<p class="text-sm text-fg-muted">{t('ai.chapters.description')}</p>
			<button
				type="button"
				onclick={ask}
				disabled={running}
				class="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				<Sparkles class="size-4" aria-hidden="true" />
				{task && !running ? t('ai.advice.askAgain') : t('ai.chapters.ask')}
			</button>
		</div>
		<div class="grid gap-1.5" aria-live="polite">
			{#if running}
				<p class="text-sm text-fg-muted">{t('ai.chapters.running')}</p>
			{:else if task && task.ok === false}
				<p class="text-sm text-danger" role="alert">{task.error}</p>
			{:else if advice}
				<p class="text-sm">{advice.summary}</p>
				{#if !advice.web_search}
					<p class="text-sm text-warn">{t('ai.chapters.noWeb')}</p>
				{/if}
				{#each advice.problems as message (message)}
					<p class="text-sm text-warn">{t('ai.metadata.searchProblem', { message })}</p>
				{/each}
				{#if advice.sources.length > 0}
					<p class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted">
						{#each advice.sources as source (source)}
							<a
								href={source}
								target="_blank"
								rel="external noreferrer nofollow"
								class="inline-flex items-center gap-1 hover:text-fg hover:underline"
							>
								{hostOf(source)}
								<ExternalLink class="size-3" aria-hidden="true" />
							</a>
						{/each}
					</p>
				{/if}
				{#if advice.suggestions.length === 0}
					<p class="text-sm text-fg-muted">{t('ai.chapters.nothing')}</p>
				{:else if !fits}
					<p class="text-sm text-warn">{t('ai.chapters.changed')}</p>
				{:else}
					<div class="flex flex-wrap items-center gap-2">
						<button
							type="button"
							onclick={() => onapply(advice.suggestions)}
							class="rounded-md border border-accent px-2.5 py-1 text-sm text-accent hover:bg-accent-soft"
						>
							{t('ai.chapters.apply', { count: advice.suggestions.length })}
						</button>
						<p class="text-xs text-fg-muted">
							{t('ai.advice.confidence', { level: t(confidenceLabel[advice.confidence]) })}
							· {t('ai.advice.model', { model: advice.model })}
						</p>
					</div>
				{/if}
			{/if}
			{#if problem}
				<p class="text-sm text-danger" role="alert">{problem}</p>
			{/if}
		</div>
	</div>
{/if}
