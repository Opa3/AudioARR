<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import { cancelJob, listJobs, retryJob, type Job, type JobStatus } from '#lib/api/system.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { jobName, jobStatusLabel, jobStatusTone } from './labels.ts';

	let { version = 0, onchange }: { version?: number; onchange?: () => void } = $props();

	const PAGE = 50;
	// Downloads are polled every minute, so finished jobs would hide everything else.
	const filters = [
		{
			value: 'open',
			label: 'system.jobs.filter.open',
			statuses: ['queued', 'running', 'failed', 'cancelled']
		},
		{ value: 'problems', label: 'system.jobs.filter.problems', statuses: ['failed'] },
		{ value: 'active', label: 'system.jobs.filter.active', statuses: ['queued', 'running'] },
		{ value: 'all', label: 'system.jobs.filter.all', statuses: [] }
	] as const satisfies readonly {
		value: string;
		label: MessageKey;
		statuses: readonly JobStatus[];
	}[];

	let filter = $state<(typeof filters)[number]['value']>('open');
	let jobs = $state<Job[] | null>(null);
	let more = $state(false);
	let problem = $state<string | null>(null);
	let busy = $state<number | null>(null);

	function statuses(): JobStatus[] {
		return [...(filters.find((choice) => choice.value === filter)?.statuses ?? [])];
	}

	async function load(): Promise<void> {
		try {
			const loaded = await listJobs({ statuses: statuses(), limit: PAGE });
			jobs = loaded;
			more = loaded.length === PAGE;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!jobs) return;
		try {
			const loaded = await listJobs({ statuses: statuses(), limit: PAGE, offset: jobs.length });
			const known = new Set(jobs.map((job) => job.id));
			jobs.push(...loaded.filter((job) => !known.has(job.id)));
			more = loaded.length === PAGE;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void version;
		void filter;
		void load();
	});

	async function act(job: Job, action: (id: number) => Promise<unknown>): Promise<void> {
		busy = job.id;
		try {
			await action(job.id);
			problem = null;
			onchange?.();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
			await load();
		}
	}

	/** The moment that tells most about the job in its state. */
	function when(job: Job): { iso: string; key: MessageKey } {
		if (job.finished_at) return { iso: job.finished_at, key: 'system.jobs.finished' };
		if (job.started_at) return { iso: job.started_at, key: 'system.jobs.started' };
		return { iso: job.run_at, key: 'system.jobs.runAt' };
	}
</script>

<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-2">
	<div class="flex flex-wrap items-center justify-between gap-2">
		<h3 class="font-semibold">{t('system.jobs')}</h3>
		<label class="flex items-center gap-2 text-sm text-fg-muted">
			{t('system.jobs.show')}
			<select
				bind:value={filter}
				class="rounded-md border border-border bg-surface px-2 py-1 text-sm text-fg"
			>
				{#each filters as choice (choice.value)}
					<option value={choice.value}>{t(choice.label)}</option>
				{/each}
			</select>
		</label>
	</div>
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
	{#if jobs === null && !problem}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if jobs && jobs.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-6 text-center text-fg-muted">
			{t('system.jobs.empty')}
		</p>
	{:else if jobs}
		<ul class="divide-y divide-border rounded-lg border border-border">
			{#each jobs as job (job.id)}
				{@const moment = when(job)}
				<li class="grid gap-1 px-3 py-2 text-sm">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						<span class="font-medium">{jobName(job.kind)}</span>
						<StatusBadge label={t(jobStatusLabel[job.status])} tone={jobStatusTone[job.status]} />
						<span class="text-fg-muted">
							{t('system.jobs.attempts', { attempts: job.attempts, max: job.max_attempts })}
						</span>
						<time
							class="text-fg-muted"
							datetime={moment.iso}
							title={formatDateTime(moment.iso, i18n.locale)}
						>
							{t(moment.key, { when: formatRelative(moment.iso, i18n.locale) })}
						</time>
						<span class="ml-auto flex gap-2">
							{#if job.status === 'failed' || job.status === 'cancelled'}
								<button
									type="button"
									disabled={busy === job.id}
									onclick={() => act(job, retryJob)}
									class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('system.jobs.retry')}
								</button>
							{:else if job.status === 'queued' || job.status === 'running'}
								<button
									type="button"
									disabled={busy === job.id}
									onclick={() => act(job, cancelJob)}
									class="rounded-md px-2 py-1 text-xs text-danger hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('system.jobs.cancel')}
								</button>
							{/if}
						</span>
					</div>
					{#if job.last_error && job.status !== 'succeeded'}
						<p class="font-mono text-xs [overflow-wrap:anywhere] text-danger">{job.last_error}</p>
					{/if}
				</li>
			{/each}
		</ul>
		{#if more}
			<button
				type="button"
				onclick={loadMore}
				class="justify-self-start rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
			>
				{t('system.jobs.more')}
			</button>
		{/if}
	{/if}
</div>
