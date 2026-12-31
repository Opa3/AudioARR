<script lang="ts">
	import {
		isRunning,
		type AiTask,
		type LibraryCandidate,
		type LibraryCheckAdvice
	} from '#lib/api/ai.ts';
	import { linkItem } from '#lib/api/inventory.ts';
	import { changePosition } from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { toneText } from '#lib/wishes/labels.ts';
	import { Sparkles } from '@lucide/svelte';
	import { confidenceLabel } from './advice';
	import {
		canLink,
		candidateFacts,
		doubtLabel,
		hours,
		orderedCandidates,
		readingLine,
		verdictLabel,
		verdictTone
	} from './libraryCheck';

	let {
		task,
		onchanged
	}: {
		task: AiTask<LibraryCheckAdvice>;
		/** A link or a volume number was applied: the list should be checked and loaded again. */
		onchanged: (what: 'link' | 'position') => Promise<void> | void;
	} = $props();

	let busy = $state(false);
	let done = $state<'link' | 'position' | null>(null);
	let problem = $state<string | null>(null);

	const advice = $derived(task.ok ? task.value : null);
	const words = $derived({
		volume: (position: string) => t('libraryCheck.volume', { position }),
		abridged: t('libraryCheck.abridged'),
		drama: t('libraryCheck.drama')
	});

	const autoLinked = (candidate: LibraryCandidate): boolean =>
		!!advice?.linked_automatically && candidate.asin === advice.best_asin;

	async function link(candidate: LibraryCandidate): Promise<void> {
		if (!advice) return;
		busy = true;
		problem = null;
		try {
			await linkItem(advice.library_item_id, { edition_asin: candidate.asin });
			done = 'link';
			await onchanged('link');
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function adoptPosition(): Promise<void> {
		const position = advice?.position;
		if (!position) return;
		busy = true;
		problem = null;
		try {
			await changePosition(position.series_id, position.book_id, {
				position: position.suggested,
				locked: true
			});
			done = 'position';
			await onchanged('position');
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<div
	class="grid gap-1.5 rounded-md border border-border bg-surface px-3 py-2 text-sm"
	aria-live="polite"
>
	{#if isRunning(task)}
		<p class="inline-flex items-center gap-1.5 text-fg-muted">
			<Sparkles class="size-4 animate-pulse" aria-hidden="true" />
			{t('libraryCheck.running')}
		</p>
	{:else if task.ok === false || !advice}
		<p class="text-danger" role="alert">{task.error ?? t('error.network')}</p>
	{:else}
		<p class="flex flex-wrap items-center gap-x-2 gap-y-0.5">
			<Sparkles class="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
			<span class={['font-medium', toneText[verdictTone[advice.verdict]]]}>
				{t(verdictLabel[advice.verdict])}
			</span>
			{#if advice.confidence}
				<span class="text-xs text-fg-muted">
					{t('ai.advice.confidence', { level: t(confidenceLabel[advice.confidence]) })}
				</span>
			{/if}
		</p>
		<p class="break-words">{advice.reason}</p>

		{#if advice.doubts.length > 0}
			<ul class="grid gap-0.5 pl-4">
				{#each advice.doubts as doubt, index (index)}
					<li class="list-disc break-words text-warn">
						{t(doubtLabel[doubt.code])}
						{#if doubt.detail}<span class="text-fg-muted">({doubt.detail})</span>{/if}
					</li>
				{/each}
			</ul>
		{/if}

		<p class="text-xs break-words text-fg-muted">
			{#if advice.folder.duration_minutes}
				{t('libraryCheck.folder', {
					audio: advice.folder.audio_files,
					duration: hours(advice.folder.duration_minutes)
				})}
			{:else}
				{t('libraryCheck.folderNoDuration', { audio: advice.folder.audio_files })}
			{/if}
			{#if readingLine(advice)}
				· {t('libraryCheck.reading')}: {readingLine(advice)}
			{/if}
		</p>

		{#if advice.position}
			<div class="flex flex-wrap items-center gap-2">
				<span class="break-words">
					{t('libraryCheck.position', {
						series: advice.position.series,
						current: advice.position.current ?? t('libraryCheck.positionNone'),
						suggested: advice.position.suggested
					})}
				</span>
				{#if done === 'position'}
					<span class="text-ok">{t('libraryCheck.positionAdopted')}</span>
				{:else}
					<button
						type="button"
						onclick={adoptPosition}
						disabled={busy}
						class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
					>
						{t('libraryCheck.adoptPosition')}
					</button>
				{/if}
			</div>
		{/if}

		{#if advice.candidates.length > 0}
			<details open={advice.verdict !== 'confirmed'} class="grid gap-1">
				<summary class="cursor-pointer text-xs font-medium text-fg-muted">
					{t('libraryCheck.candidates')} ({advice.candidates.length})
				</summary>
				{#if advice.choice_reason}
					<p class="mt-1 text-xs break-words text-fg-muted">{advice.choice_reason}</p>
				{/if}
				<ul class="mt-1 divide-y divide-border">
					{#each orderedCandidates(advice) as candidate (candidate.asin)}
						<li class="flex flex-wrap items-start gap-x-3 gap-y-1 py-1.5">
							<div class="grid min-w-0 flex-1 basis-56 gap-0.5">
								<span class="break-words">
									<span class="font-medium">{candidate.title}</span>
									{#if candidate.subtitle}
										<span class="text-fg-muted">: {candidate.subtitle}</span>
									{/if}
								</span>
								<span class="text-xs break-words text-fg-muted">
									{candidateFacts(candidate, words).join(' · ')} · {candidate.asin}
								</span>
								<span class="flex flex-wrap gap-2 text-xs">
									{#if candidate.asin === advice.best_asin}
										<span class="rounded bg-accent-soft px-1.5">{t('libraryCheck.best')}</span>
									{/if}
									{#if candidate.linked || autoLinked(candidate)}
										<span class="text-fg-muted">{t('libraryCheck.linkedNow')}</span>
									{/if}
								</span>
							</div>
							{#if canLink(candidate) && !autoLinked(candidate) && done !== 'link'}
								<button
									type="button"
									onclick={() => link(candidate)}
									disabled={busy}
									class={[
										'rounded-md px-3 py-1 text-sm disabled:opacity-50',
										candidate.asin === advice.best_asin
											? 'bg-accent font-medium text-accent-fg'
											: 'border border-border hover:bg-surface-sunken'
									]}
								>
									{t('libraryCheck.link')}
								</button>
							{/if}
						</li>
					{/each}
				</ul>
			</details>
		{:else if advice.verdict !== 'confirmed'}
			<p class="text-xs text-fg-muted">{t('libraryCheck.noCandidates')}</p>
		{/if}

		{#if done === 'link'}
			<p class="text-ok">{t('libraryCheck.linked')}</p>
		{:else if advice.linked_automatically}
			<p class="text-ok">{t('libraryCheck.linkedAutomatically')}</p>
		{/if}
		{#each advice.problems as message (message)}
			<p class="text-xs text-warn">{t('libraryCheck.problem', { message })}</p>
		{/each}
		<p class="text-xs text-fg-muted">
			{t('ai.advice.model', { model: advice.model })}
			{#if task.finished_at}
				· {formatDateTime(task.finished_at, i18n.locale)}
			{/if}
		</p>
	{/if}
	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}
</div>
