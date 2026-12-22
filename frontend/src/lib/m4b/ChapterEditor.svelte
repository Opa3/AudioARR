<script lang="ts">
	import ChapterNameAdvice from '#lib/ai/ChapterNameAdvice.svelte';
	import { applySuggestions } from '#lib/ai/chapterNames.ts';
	import type { ChapterSuggestion } from '#lib/api/ai.ts';
	import {
		chapterTime,
		getChapters,
		namesToSave,
		renameChapters,
		type ChapterList
	} from '#lib/api/m4b.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';
	import { chapterSourceLabel } from './labels';

	let {
		conversionId,
		onsave
	}: {
		conversionId: number;
		/** After the names were saved. */
		onsave: () => void;
	} = $props();

	let list = $state<ChapterList | null>(null);
	let titles = $state<string[]>([]);
	let loadProblem = $state<string | null>(null);
	let problem = $state<string | null>(null);
	let saving = $state(false);
	let saved = $state(false);
	/** Chapters whose field holds an AI suggestion that is not saved yet. */
	let suggested = $state<number[]>([]);

	const names = $derived(namesToSave(titles));
	const changed = $derived(
		list !== null &&
			names !== null &&
			names.some((title, index) => title !== list?.chapters[index]?.title)
	);
	// A conversion waiting for the review continues with the names as they are.
	const canSave = $derived(
		list !== null && list.editable && names !== null && (changed || list.status === 'review')
	);

	function take(loaded: ChapterList): void {
		list = loaded;
		titles = loaded.chapters.map((chapter) => chapter.title);
		suggested = [];
	}

	function fillIn(suggestions: ChapterSuggestion[]): void {
		const applied = applySuggestions(titles, suggestions);
		titles = applied.titles;
		suggested = [...new Set([...suggested, ...applied.indexes])];
		saved = false;
	}

	onMount(async () => {
		try {
			take(await getChapters(conversionId));
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	});

	async function save(): Promise<void> {
		if (names === null) return;
		saving = true;
		problem = null;
		saved = false;
		try {
			take(await renameChapters(conversionId, names));
			saved = true;
			onsave();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = false;
		}
	}
</script>

<div class="grid gap-2 rounded-md border border-border bg-surface px-3 py-2">
	{#if loadProblem}
		<p class="text-sm text-danger" role="alert">{loadProblem}</p>
	{:else if list === null}
		<p class="text-sm text-fg-muted">{t('common.loading')}</p>
	{:else}
		<p class="text-xs text-fg-muted">
			{t('m4b.chapters.source', { source: t(chapterSourceLabel[list.source]) })}
			{#if list.confirmed}· {t('m4b.chapters.confirmed')}{/if}
		</p>
		{#if list.all_generic && list.editable}
			<p class="text-sm text-warn">{t('m4b.chapters.allGeneric')}</p>
		{/if}
		{#if !list.editable}
			<p class="text-sm text-fg-muted">{t('m4b.chapters.locked')}</p>
		{:else if list.chapters.some((chapter) => chapter.generic)}
			<ChapterNameAdvice {conversionId} chapterCount={list.chapters.length} onapply={fillIn} />
		{/if}
		{#if suggested.length > 0}
			<p class="text-sm text-accent" role="status">
				{t('ai.chapters.filledIn', { count: suggested.length })}
			</p>
		{/if}
		<ol class="grid gap-1.5">
			{#each list.chapters as chapter, index (chapter.index)}
				<li class="grid grid-cols-[4.5rem_1fr] items-center gap-2">
					<span class="text-xs text-fg-muted tabular-nums">{chapterTime(chapter.start)}</span>
					<input
						type="text"
						bind:value={titles[index]}
						disabled={!list.editable || saving}
						maxlength="200"
						aria-label={t('m4b.chapters.name', { index: chapter.index })}
						class={[
							'min-w-0 rounded-md border bg-surface-raised px-2 py-1 text-sm disabled:opacity-60',
							!titles[index]?.trim()
								? 'border-danger'
								: suggested.includes(chapter.index) && titles[index] !== list.chapters[index]?.title
									? 'border-accent'
									: 'border-border'
						]}
					/>
				</li>
			{/each}
		</ol>
		{#if list.editable}
			<div class="flex flex-wrap items-center gap-2">
				<button
					type="button"
					onclick={save}
					disabled={!canSave || saving}
					class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{list.status === 'review' ? t('m4b.chapters.confirm') : t('m4b.chapters.save')}
				</button>
				{#if names === null}
					<p class="text-sm text-danger">{t('m4b.chapters.empty')}</p>
				{/if}
				{#if problem}
					<p class="text-sm text-danger" role="alert">{problem}</p>
				{:else if saved}
					<p class="text-sm text-ok" role="status">{t('m4b.chapters.saved')}</p>
				{/if}
			</div>
		{/if}
	{/if}
</div>
