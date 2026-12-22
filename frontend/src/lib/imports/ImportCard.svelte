<script lang="ts">
	import { resolve } from '$app/paths';
	import { canRunAgain, runImport, type ImportJob, type ImportProblem } from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { hasMessage, i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { importStatusLabel, importStatusTone, problemText, stepText } from './labels';

	let {
		job,
		showWish = true,
		onchange
	}: {
		job: ImportJob;
		/** Name links to the wish (off on the wish's own page). */
		showWish?: boolean;
		/** The import after it was started again. */
		onchange: (job: ImportJob) => void;
	} = $props();

	let accept = $state<string[]>([]);
	let busy = $state(false);
	let problem = $state<string | null>(null);

	const name = $derived(job.source_path.split('/').filter(Boolean).at(-1) ?? job.source_path);
	const when = $derived(job.finished_at ?? job.started_at ?? job.created_at);
	const runnable = $derived(canRunAgain(job));
	const decided = $derived(job.status === 'needs_attention' || job.status === 'failed');
	/** In the list of all imports a decision is made on the page of the wish, where the catalog
	 * and the download are side by side. */
	const decideOnWish = $derived(
		showWish && job.status === 'needs_attention' && job.wish_id !== null
	);

	/** Overridable problems, one entry per code: accepting a code accepts all its files. */
	const confirmable = $derived.by(() => {
		const byCode: Record<string, ImportProblem[]> = {};
		for (const entry of job.problems) {
			if (!entry.overridable || job.accepted.includes(entry.code)) continue;
			(byCode[entry.code] ??= []).push(entry);
		}
		return Object.entries(byCode).map(([code, problems]) => ({ code, problems }));
	});
	const blocking = $derived(job.problems.filter((entry) => !entry.overridable));

	function codeText(code: string): string {
		const key = `import.problem.${code}`;
		return hasMessage(key) ? t(key) : code;
	}

	function where(entry: ImportProblem): string {
		return entry.detail || entry.rel_path;
	}

	async function run(): Promise<void> {
		busy = true;
		problem = null;
		try {
			onchange(await runImport(job.id, accept));
			accept = [];
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<li class="grid gap-2 px-4 py-3">
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
		{#if showWish && job.wish_id !== null}
			<a
				href={resolve('/wishes/[id]', { id: String(job.wish_id) })}
				class="font-medium break-all hover:underline"
			>
				{name}
			</a>
		{:else}
			<span class="font-medium break-all">{name}</span>
		{/if}
		<StatusBadge label={t(importStatusLabel[job.status])} tone={importStatusTone[job.status]} />
		<time datetime={when} title={formatDateTime(when, i18n.locale)} class="text-xs text-fg-muted">
			{formatRelative(when, i18n.locale)}
		</time>
	</div>
	<p class="text-sm break-all text-fg-muted">{t('import.source', { path: job.source_path })}</p>
	{#if job.target}
		<p class="text-sm break-all">{t('import.target', { path: job.target })}</p>
	{/if}

	{#if decideOnWish}
		{#if job.problems.length > 0}
			<ul class="list-disc pl-5 text-sm">
				{#each job.problems as entry, index (index)}
					<li>{problemText(entry)}</li>
				{/each}
			</ul>
		{/if}
	{:else if decided && (blocking.length > 0 || confirmable.length > 0)}
		<div class="grid gap-2 rounded-md border border-border bg-surface px-3 py-2">
			{#if blocking.length > 0}
				<div class="grid gap-1">
					<p class="text-sm font-medium text-danger">{t('import.blocking')}</p>
					<ul class="list-disc pl-5 text-sm">
						{#each blocking as entry, index (index)}
							<li>{problemText(entry)}</li>
						{/each}
					</ul>
					{#if runnable}
						<p class="text-xs text-fg-muted">{t('import.blockingHint')}</p>
					{/if}
				</div>
			{/if}
			{#if confirmable.length > 0}
				<fieldset class="grid gap-1.5">
					<legend class="mb-1 text-sm font-medium text-warn">{t('import.confirmable')}</legend>
					{#each confirmable as group (group.code)}
						<label class="flex items-start gap-2 text-sm">
							<input
								type="checkbox"
								value={group.code}
								bind:group={accept}
								disabled={!runnable || busy}
								class="mt-0.5 size-4 accent-accent"
							/>
							<span class="grid gap-0.5">
								<span>{codeText(group.code)}</span>
								{#each group.problems.filter(where) as entry, index (index)}
									<span class="text-xs break-all text-fg-muted">{where(entry)}</span>
								{/each}
							</span>
						</label>
					{/each}
				</fieldset>
			{/if}
		</div>
	{/if}

	{#if job.warnings.length > 0}
		<div class="grid gap-0.5 text-sm">
			<p class="font-medium text-warn">{t('import.warnings')}</p>
			<ul class="list-disc pl-5">
				{#each job.warnings as entry, index (index)}
					<li>{problemText(entry)}</li>
				{/each}
			</ul>
		</div>
	{/if}
	{#if job.accepted.length > 0}
		<p class="text-xs text-fg-muted">
			{t('import.accepted', { problems: job.accepted.map(codeText).join(', ') })}
		</p>
	{/if}
	{#if job.error && job.status !== 'needs_attention'}
		<p class="text-sm break-words text-danger">{job.error}</p>
	{/if}

	{#if decideOnWish && job.wish_id !== null}
		<div>
			<a
				href={resolve('/wishes/[id]#decision', { id: String(job.wish_id) })}
				class="inline-flex min-h-9 items-center rounded-md bg-accent px-3.5 py-1.5 text-sm font-bold text-accent-fg"
			>
				{t('wishes.decide')}
			</a>
		</div>
	{:else if runnable}
		<div class="flex flex-wrap items-center gap-2">
			<button
				type="button"
				onclick={run}
				disabled={busy}
				class={[
					'rounded-md px-3 py-1.5 text-sm disabled:opacity-50',
					accept.length > 0
						? 'bg-accent font-medium text-accent-fg'
						: 'border border-border hover:bg-surface-sunken'
				]}
			>
				{accept.length > 0 ? t('import.confirmAndRun') : t('import.runAgain')}
			</button>
			{#if problem}
				<p class="text-sm text-danger" role="alert">{problem}</p>
			{/if}
		</div>
	{/if}

	{#if job.steps.length > 0}
		<details class="text-sm">
			<summary class="cursor-pointer text-xs text-fg-muted hover:text-fg">
				{t('import.steps', { count: job.steps.length })}
			</summary>
			<ol class="mt-1 grid gap-1 border-l border-border pl-3">
				{#each job.steps as entry, index (index)}
					<li class="grid">
						<span>
							{stepText(entry)}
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
