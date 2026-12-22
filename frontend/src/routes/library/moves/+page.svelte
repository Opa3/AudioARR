<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		getRun,
		listRuns,
		moveCodes,
		runBusy,
		undoRun,
		type Move,
		type MoveCode,
		type MoveNote,
		type MoveStatus,
		type Run,
		type RunSummary
	} from '#lib/api/moves.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { toneText, type Tone } from '#lib/wishes/labels.ts';
	import { ArrowLeft, ArrowRight, RefreshCw } from '@lucide/svelte';

	const PAGE = 20;

	const statusLabel: Record<MoveStatus, MessageKey> = {
		pending: 'moves.status.pending',
		moving: 'moves.status.moving',
		done: 'moves.status.done',
		failed: 'moves.status.failed',
		undone: 'moves.status.undone'
	};
	const statusTone: Record<MoveStatus, Tone> = {
		pending: 'muted',
		moving: 'warn',
		done: 'ok',
		failed: 'danger',
		undone: 'muted'
	};
	const absTone: Record<string, Tone> = {
		kept: 'ok',
		found: 'ok',
		new_item: 'warn',
		not_found: 'danger'
	};

	let runs = $state<RunSummary[] | null>(null);
	let total = $state(0);
	let problem = $state<string | null>(null);
	let open = $state<Record<string, Run>>({});
	let confirming = $state<string | null>(null);
	let undoing = $state<string | null>(null);
	let notice = $state<string | null>(null);
	let loadingMore = $state(false);

	async function load(): Promise<void> {
		try {
			const page = await listRuns(Math.max(PAGE, runs?.length ?? 0));
			runs = page.runs;
			total = page.total;
			for (const runId of Object.keys(open)) {
				open[runId] = await getRun(runId);
			}
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!runs) return;
		loadingMore = true;
		try {
			const page = await listRuns(PAGE, runs.length);
			const known = new Set(runs.map((run) => run.run_id));
			runs.push(...page.runs.filter((run) => !known.has(run.run_id)));
			total = page.total;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	async function toggle(runId: string): Promise<void> {
		if (open[runId]) {
			delete open[runId];
			return;
		}
		try {
			open[runId] = await getRun(runId);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function undo(runId: string): Promise<void> {
		undoing = runId;
		try {
			const back = await undoRun(runId);
			open[back.run_id] = back;
			confirming = null;
			notice = t('moves.undoStarted');
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			undoing = null;
		}
	}

	void load();

	const working = $derived(
		(runs?.some((run) => run.finished_at === null) ?? false) ||
			Object.values(open).some((run) => runBusy(run))
	);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(load, 3_000);
		return () => clearInterval(timer);
	});

	function noteText(note: MoveNote): string {
		if ((moveCodes as readonly string[]).includes(note.code)) {
			const text = t(`moves.code.${note.code as MoveCode}` as MessageKey);
			return note.detail ? `${text} (${note.detail})` : text;
		}
		return t(`moves.warning.${note.code}` as MessageKey, { detail: note.detail });
	}

	function errorText(move: Move): string {
		const text = move.error_code ? t(`moves.code.${move.error_code}` as MessageKey) : '';
		return [text, move.error].filter(Boolean).join(': ');
	}

	function counts(run: RunSummary): string {
		return (Object.entries(run.counts) as [MoveStatus, number][])
			.map(([status, count]) => `${t(statusLabel[status])}: ${count}`)
			.join(' · ');
	}

	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const dangerClass =
		'rounded-md bg-danger px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
</script>

<p class="mb-2">
	<a
		href={resolve('/library/review')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('moves.back')}
	</a>
</p>

<PageHeader title={t('moves.title')}>
	{#snippet actions()}
		<button type="button" onclick={load} class={buttonClass} aria-label={t('moves.refresh')}>
			<RefreshCw class={working ? 'size-4 animate-spin' : 'size-4'} aria-hidden="true" />
		</button>
	{/snippet}
</PageHeader>

<div class="grid max-w-5xl grid-cols-1 gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('moves.help')}</p>

	{#if notice}
		<p class="text-ok" role="status">{notice}</p>
	{/if}
	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}

	<h2 class="font-semibold">{t('moves.runs.title')}</h2>
	{#if runs === null}
		{#if !problem}<p class="text-fg-muted">{t('common.loading')}</p>{/if}
	{:else if runs.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{t('moves.runs.empty')}
		</p>
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each runs as run (run.run_id)}
				<li class="grid gap-2 px-4 py-3 text-sm">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						<span class="font-medium" title={formatDateTime(run.created_at, i18n.locale)}>
							{formatRelative(run.created_at, i18n.locale)}
						</span>
						<span class="text-fg-muted">
							{run.auto ? t('moves.runs.auto') : t('moves.runs.by', { name: run.requested_by })}
						</span>
						{#if run.undo}
							<span class="rounded bg-surface-sunken px-1.5 text-xs">{t('moves.runs.undo')}</span>
						{/if}
						{#if run.finished_at === null}
							<span class="text-xs text-warn">{t('moves.runs.open')}</span>
						{/if}
						<span class="text-fg-muted">{t('moves.runs.total', { count: run.total })}</span>
					</div>
					<p class="text-xs text-fg-muted">{counts(run)}</p>
					<div class="flex flex-wrap gap-2">
						<button
							type="button"
							onclick={() => toggle(run.run_id)}
							aria-expanded={Boolean(open[run.run_id])}
							class={buttonClass}
						>
							{t('moves.runs.details')}
						</button>
						{#if run.can_undo > 0 && run.finished_at !== null}
							{#if confirming === run.run_id}
								<button
									type="button"
									onclick={() => undo(run.run_id)}
									disabled={undoing === run.run_id}
									class={dangerClass}
								>
									{t('moves.undoConfirm', { count: run.can_undo })}
								</button>
								<button type="button" onclick={() => (confirming = null)} class={buttonClass}>
									{t('moves.plan.cancel')}
								</button>
							{:else}
								<button type="button" onclick={() => (confirming = run.run_id)} class={buttonClass}>
									{t('moves.undo')}
								</button>
							{/if}
						{/if}
					</div>

					{#if open[run.run_id]}
						<ul class="grid gap-2 border-t border-border pt-2">
							{#each open[run.run_id].moves as move (move.id)}
								<li class="grid gap-0.5">
									<span class={['text-xs font-medium', toneText[statusTone[move.status]]]}>
										{t(statusLabel[move.status])}
										{#if move.finished_at}
											<span class="font-normal text-fg-muted">
												· {formatRelative(move.finished_at, i18n.locale)}
											</span>
										{/if}
									</span>
									<span class="break-all">{move.from_path}</span>
									<span class="break-all">
										<ArrowRight class="inline size-3" aria-hidden="true" />
										{move.to_path}
									</span>
									{#if move.status === 'failed'}
										<span class="text-xs break-words text-danger">{errorText(move)}</span>
									{/if}
									{#if move.abs_state}
										<span
											class={[
												'text-xs',
												absTone[move.abs_state]
													? toneText[absTone[move.abs_state]]
													: 'text-fg-muted'
											]}
										>
											{t(`moves.abs.${move.abs_state}` as MessageKey)}
										</span>
									{/if}
									{#if move.created_dirs.length > 0}
										<span class="text-xs break-all text-fg-muted">
											{t('moves.createdDirs', { folders: move.created_dirs.join(', ') })}
										</span>
									{/if}
									{#if move.removed_dirs.length > 0}
										<span class="text-xs break-all text-fg-muted">
											{t('moves.removedDirs', { folders: move.removed_dirs.join(', ') })}
										</span>
									{/if}
									{#each move.warnings as note, index (index)}
										<span class="text-xs break-words text-fg-muted">{noteText(note)}</span>
									{/each}
								</li>
							{/each}
							{#each open[run.run_id].refused as step (step.library_item_id)}
								<li class="grid gap-0.5">
									<span class="text-xs font-medium text-danger">{t('moves.plan.refused')}</span>
									<span class="break-all">{step.source}</span>
									{#each step.problems as note, index (index)}
										<span class="text-xs break-words text-danger">{noteText(note)}</span>
									{/each}
								</li>
							{/each}
						</ul>
					{/if}
				</li>
			{/each}
		</ul>
		{#if runs.length < total}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class={['justify-self-start', buttonClass]}
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}
</div>
