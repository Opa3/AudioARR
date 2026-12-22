<script lang="ts">
	import {
		askMetadataAdvice,
		getAiTask,
		getAiUsage,
		isRunning,
		lastMetadataAdvice,
		type AiTask,
		type BookSuggestion,
		type MetadataAdvice,
		type MetadataField
	} from '#lib/api/ai.ts';
	import { changeBook, changePosition } from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDate, formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink, Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';
	import { fieldLabel, hostOf, requestsFor } from './metadata';

	let {
		seriesId,
		onapplied
	}: {
		seriesId: number;
		/** A suggestion was applied: the series should be loaded again. */
		onapplied: () => Promise<void> | void;
	} = $props();

	const POLL_MS = 3000;

	let configured = $state(false);
	let task = $state<AiTask<MetadataAdvice> | null>(null);
	let problem = $state<string | null>(null);
	/** ``bookId:field`` -> picked; missing means picked. */
	let dropped = $state<Record<string, boolean>>({});
	let applied = $state<Record<number, boolean>>({});
	let applying = $state<number | null>(null);
	let applyProblems = $state<Record<number, string>>({});
	let timer: ReturnType<typeof setTimeout> | undefined;

	const running = $derived(task !== null && isRunning(task));
	const advice = $derived(task?.ok ? task.value : null);

	function show(next: AiTask<MetadataAdvice>): void {
		if (next.id !== task?.id) {
			dropped = {};
			applied = {};
			applyProblems = {};
		}
		task = next;
		clearTimeout(timer);
		if (isRunning(next)) timer = setTimeout(poll, POLL_MS);
	}

	async function poll(): Promise<void> {
		if (!task) return;
		try {
			show(await getAiTask<MetadataAdvice>(task.id));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function ask(): Promise<void> {
		problem = null;
		try {
			show(await askMetadataAdvice(seriesId));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	function key(suggestion: BookSuggestion, field: MetadataField): string {
		return `${suggestion.book_id}:${field}`;
	}

	function pickedOf(suggestion: BookSuggestion): Set<MetadataField> {
		return new Set(
			suggestion.changes
				.map((change) => change.field)
				.filter((field) => !dropped[key(suggestion, field)])
		);
	}

	async function apply(suggestion: BookSuggestion): Promise<void> {
		const requests = requestsFor(suggestion, pickedOf(suggestion));
		applying = suggestion.book_id;
		delete applyProblems[suggestion.book_id];
		try {
			if (requests.book) await changeBook(suggestion.book_id, requests.book);
			if (requests.position) {
				await changePosition(seriesId, suggestion.book_id, requests.position);
			}
			applied[suggestion.book_id] = true;
			await onapplied();
		} catch (cause) {
			applyProblems[suggestion.book_id] = problemOf(cause).message ?? t('error.network');
		} finally {
			applying = null;
		}
	}

	function shown(field: MetadataField, value: string | null): string {
		if (value === null) return t('ai.metadata.empty');
		return field === 'release_date' ? formatDate(value, i18n.locale) : value;
	}

	onMount(async () => {
		try {
			configured = (await getAiUsage()).configured;
			if (!configured) return;
			const last = await lastMetadataAdvice(seriesId);
			if (last) show(last);
		} catch {
			// Without AI the page works as before.
			configured = false;
		}
	});

	onDestroy(() => clearTimeout(timer));
</script>

{#if configured}
	<section
		class="grid gap-2 rounded-lg border border-border bg-surface-raised px-4 py-3"
		aria-labelledby="metadata-title"
	>
		<header class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0 flex-1 basis-64">
				<h2 id="metadata-title" class="font-semibold">{t('ai.metadata.title')}</h2>
				<p class="text-sm text-fg-muted">{t('ai.metadata.description')}</p>
			</div>
			<button
				type="button"
				onclick={ask}
				disabled={running}
				class="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				<Sparkles class="size-4" aria-hidden="true" />
				{task && !running ? t('ai.advice.askAgain') : t('ai.metadata.ask')}
			</button>
		</header>

		<div class="grid gap-2" aria-live="polite">
			{#if running}
				<p class="text-sm text-fg-muted">{t('ai.metadata.running')}</p>
			{:else if task && task.ok === false}
				<p class="text-sm text-danger" role="alert">{task.error}</p>
			{:else if advice}
				<p class="text-sm">{advice.summary}</p>
				{#if !advice.web_search}
					<p class="text-sm text-warn">{t('ai.metadata.noWeb')}</p>
				{/if}
				{#each advice.problems as message (message)}
					<p class="text-sm text-warn">{t('ai.metadata.searchProblem', { message })}</p>
				{/each}
				{#if advice.suggestions.length === 0}
					<p class="text-sm text-fg-muted">{t('ai.metadata.nothing')}</p>
				{:else}
					<ul class="divide-y divide-border rounded-md border border-border">
						{#each advice.suggestions as suggestion (suggestion.book_id)}
							<li class="grid gap-2 px-3 py-2.5">
								<p class="font-medium">
									{#if suggestion.position}
										<span class="text-fg-muted">{suggestion.position}.</span>
									{/if}
									{suggestion.title}
								</p>
								<fieldset class="grid gap-1.5" disabled={applied[suggestion.book_id]}>
									<legend class="sr-only">
										{t('ai.metadata.changesOf', { title: suggestion.title })}
									</legend>
									{#each suggestion.changes as change (change.field)}
										<label class="flex items-start gap-2 text-sm">
											<input
												type="checkbox"
												class="mt-0.5"
												checked={!dropped[key(suggestion, change.field)]}
												onchange={(event) =>
													(dropped[key(suggestion, change.field)] = !event.currentTarget.checked)}
											/>
											<span class="min-w-0">
												<span class="font-medium">{t(fieldLabel[change.field])}:</span>
												{#if change.field === 'description'}
													<span class="line-clamp-3">{change.suggested}</span>
												{:else}
													<span class="text-fg-muted line-through">
														{shown(change.field, change.current)}
													</span>
													→ {shown(change.field, change.suggested)}
												{/if}
											</span>
										</label>
									{/each}
								</fieldset>
								<p class="text-sm text-fg-muted">{suggestion.reason}</p>
								<p class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted">
									{#each suggestion.sources as source (source)}
										<a
											href={source}
											target="_blank"
											rel="external noreferrer nofollow"
											class="inline-flex items-center gap-1 hover:text-fg hover:underline"
										>
											{hostOf(source)}
											<ExternalLink class="size-3" aria-hidden="true" />
										</a>
									{:else}
										<span class="text-warn">{t('ai.metadata.noSource')}</span>
									{/each}
								</p>
								<div class="flex flex-wrap items-center gap-3">
									{#if applied[suggestion.book_id]}
										<p class="text-sm text-ok">{t('ai.metadata.applied')}</p>
									{:else}
										<button
											type="button"
											onclick={() => apply(suggestion)}
											disabled={applying !== null || pickedOf(suggestion).size === 0}
											class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
										>
											{t('ai.metadata.apply')}
										</button>
									{/if}
									{#if applyProblems[suggestion.book_id]}
										<p class="text-sm text-danger" role="alert">
											{applyProblems[suggestion.book_id]}
										</p>
									{/if}
								</div>
							</li>
						{/each}
					</ul>
				{/if}
				<p class="text-xs text-fg-muted">
					{t('ai.advice.model', { model: advice.model })}
					{#if task?.finished_at}
						· {formatDateTime(task.finished_at, i18n.locale)}
					{/if}
				</p>
			{/if}
			{#if problem}
				<p class="text-sm text-danger" role="alert">{problem}</p>
			{/if}
		</div>
	</section>
{/if}
