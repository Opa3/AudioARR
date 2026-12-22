<script lang="ts">
	import {
		cancelConversion,
		canCancel,
		canRetry,
		retryConversion,
		type Conversion
	} from '#lib/api/m4b.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatPercent, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import ChapterEditor from './ChapterEditor.svelte';
	import { m4bEngineLabel, m4bStatusLabel, m4bStatusTone, m4bStepText } from './labels';

	let {
		conversion,
		title,
		onchange
	}: {
		conversion: Conversion;
		/** Instead of "M4B", for example the book folder in a list of several books. */
		title?: string;
		/** After an action: load again. */
		onchange: () => void;
	} = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	let allowReencode = $state(false);
	let showChapters = $state(false);

	const when = $derived(
		conversion.finished_at ??
			conversion.encode_started_at ??
			conversion.started_at ??
			conversion.created_at
	);
	const problems = $derived(conversion.result?.problems ?? []);
	// Skipped because the profile does not allow encoding again: a person may allow it here.
	const offerReencode = $derived(
		canRetry(conversion) && !conversion.allow_reencode && conversion.mode !== 'copy'
	);
	// Audiobookshelf's encoder failed: AudioARR's own pipeline may still manage it.
	const offerFfmpeg = $derived(
		conversion.engine === 'audiobookshelf' &&
			(conversion.status === 'failed' || conversion.status === 'cancelled')
	);
	const modeText = $derived.by(() => {
		if (conversion.mode === 'copy') return t('m4b.mode.copy');
		if (conversion.mode === 'encode')
			return t('m4b.mode.encode', { bitrate: conversion.encode_options?.bitrate ?? '?' });
		return null;
	});

	$effect(() => {
		if (conversion.status === 'review') showChapters = true;
	});

	async function act(action: () => Promise<unknown>): Promise<void> {
		busy = true;
		problem = null;
		try {
			await action();
			onchange();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<li class="grid gap-2 px-4 py-3">
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
		<span class="font-medium break-words">{title ?? t('m4b.title')}</span>
		<StatusBadge
			label={t(m4bStatusLabel[conversion.status])}
			tone={m4bStatusTone[conversion.status]}
		/>
		<time datetime={when} title={formatDateTime(when, i18n.locale)} class="text-xs text-fg-muted">
			{formatRelative(when, i18n.locale)}
		</time>
		<span class="text-xs text-fg-muted">{t(m4bEngineLabel[conversion.engine])}</span>
		{#if modeText}
			<span class="text-xs text-fg-muted">{modeText}</span>
		{/if}
		{#if conversion.chapter_count !== null}
			<span class="text-xs text-fg-muted">
				{t('m4b.chapterCount', { count: conversion.chapter_count })}
			</span>
		{/if}
	</div>

	{#if conversion.message}
		<p class="text-sm break-words">{conversion.message}</p>
	{/if}
	{#if conversion.status === 'waiting' && conversion.wait_until}
		<p class="text-sm text-fg-muted">
			{t('m4b.waitUntil', { date: formatDateTime(conversion.wait_until, i18n.locale) })}
		</p>
	{/if}
	{#if conversion.status === 'encoding' && conversion.progress !== null}
		<div class="flex items-center gap-3">
			<progress
				max="100"
				value={conversion.progress}
				aria-label={t('m4b.status.encoding')}
				class="h-1.5 w-full accent-accent"
			></progress>
			<span class="shrink-0 text-xs text-fg-muted tabular-nums">
				{t('m4b.progress', { percent: formatPercent(conversion.progress / 100, i18n.locale) })}
			</span>
		</div>
	{/if}
	{#if problems.length > 0}
		<ul class="list-disc pl-5 text-sm text-danger">
			{#each problems as entry, index (index)}
				<li class="break-words">{entry}</li>
			{/each}
		</ul>
	{:else if conversion.error && conversion.status !== 'completed'}
		<p class="text-sm break-words text-danger">{conversion.error}</p>
	{/if}

	<div class="flex flex-wrap items-center gap-2">
		{#if conversion.chapter_count}
			<button
				type="button"
				onclick={() => (showChapters = !showChapters)}
				aria-expanded={showChapters}
				class={buttonClass}
			>
				{showChapters ? t('m4b.chapters.hide') : t('m4b.chapters.show')}
			</button>
		{/if}
		{#if canRetry(conversion)}
			{#if offerReencode}
				<label class="flex items-center gap-2 text-sm">
					<input type="checkbox" bind:checked={allowReencode} class="size-4 accent-accent" />
					{t('m4b.allowReencode')}
				</label>
			{/if}
			<button
				type="button"
				disabled={busy}
				onclick={() => act(() => retryConversion(conversion.id, allowReencode ? true : undefined))}
				class={buttonClass}
			>
				{conversion.status === 'waiting' ? t('m4b.startNow') : t('m4b.retry')}
			</button>
			{#if offerFfmpeg}
				<button
					type="button"
					disabled={busy}
					onclick={() =>
						act(() => retryConversion(conversion.id, allowReencode ? true : undefined, 'ffmpeg'))}
					class={buttonClass}
				>
					{t('m4b.retryFfmpeg')}
				</button>
			{/if}
		{/if}
		{#if canCancel(conversion)}
			<button
				type="button"
				disabled={busy}
				onclick={() => act(() => cancelConversion(conversion.id))}
				class={[buttonClass, 'text-danger']}
			>
				{t('m4b.cancel')}
			</button>
		{/if}
		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</div>

	{#if showChapters && conversion.chapter_count}
		<ChapterEditor conversionId={conversion.id} onsave={onchange} />
	{/if}

	{#if conversion.steps.length > 0}
		<details class="text-sm">
			<summary class="cursor-pointer text-xs text-fg-muted hover:text-fg">
				{t('m4b.steps', { count: conversion.steps.length })}
			</summary>
			<ol class="mt-1 grid gap-1 border-l border-border pl-3">
				{#each conversion.steps as entry, index (index)}
					<li class="grid">
						<span>
							{m4bStepText(entry)}
							<time
								datetime={entry.at}
								title={formatDateTime(entry.at, i18n.locale)}
								class="text-xs text-fg-muted"
							>
								· {formatRelative(entry.at, i18n.locale)}
							</time>
						</span>
						{#if entry.message}
							<span class="text-xs break-words text-fg-muted">{entry.message}</span>
						{/if}
					</li>
				{/each}
			</ol>
		</details>
	{/if}
</li>
