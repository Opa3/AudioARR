<script lang="ts">
	import {
		askReleaseAdvice,
		getAiTask,
		getAiUsage,
		isRunning,
		lastReleaseAdvice,
		type AiTask,
		type ReleaseAdvice
	} from '#lib/api/ai.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';
	import { confidenceLabel } from './advice';

	let {
		wishId,
		onadvice
	}: {
		wishId: number;
		/** The newest finished advice, or `null` while there is none. */
		onadvice: (advice: ReleaseAdvice | null) => void;
	} = $props();

	const POLL_MS = 3000;

	let configured = $state(false);
	let task = $state<AiTask<ReleaseAdvice> | null>(null);
	let problem = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;

	const running = $derived(task !== null && isRunning(task));
	const advice = $derived(task?.ok ? task.value : null);

	function show(next: AiTask<ReleaseAdvice>): void {
		task = next;
		clearTimeout(timer);
		if (isRunning(next)) {
			timer = setTimeout(poll, POLL_MS);
			return;
		}
		onadvice(next.ok ? next.value : null);
	}

	async function poll(): Promise<void> {
		if (!task) return;
		try {
			show(await getAiTask<ReleaseAdvice>(task.id));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function ask(): Promise<void> {
		problem = null;
		try {
			show(await askReleaseAdvice(wishId));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(async () => {
		try {
			configured = (await getAiUsage()).configured;
			if (!configured) return;
			const last = await lastReleaseAdvice(wishId);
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
		aria-labelledby="advice-title"
	>
		<header class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0 flex-1 basis-64">
				<h2 id="advice-title" class="font-semibold">{t('ai.advice.title')}</h2>
				<p class="text-sm text-fg-muted">{t('ai.advice.description')}</p>
			</div>
			<button
				type="button"
				onclick={ask}
				disabled={running}
				class="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				<Sparkles class="size-4" aria-hidden="true" />
				{task && !running ? t('ai.advice.askAgain') : t('ai.advice.ask')}
			</button>
		</header>

		<div aria-live="polite">
			{#if running}
				<p class="text-sm text-fg-muted">{t('ai.advice.running')}</p>
			{:else if task && task.ok === false}
				<p class="text-sm text-danger" role="alert">{task.error}</p>
			{:else if advice}
				<p class="text-sm">{advice.summary}</p>
				<p class="mt-1 text-xs text-fg-muted">
					{advice.recommended_release_id === null
						? t('ai.advice.none')
						: t('ai.advice.confidence', { level: t(confidenceLabel[advice.confidence]) })}
					· {t('ai.advice.model', { model: advice.model })}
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
