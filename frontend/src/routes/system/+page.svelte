<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		getHealth,
		getSystemStatus,
		type HealthReport,
		type SystemStatus
	} from '#lib/api/system.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import BackupPanel from '#lib/system/BackupPanel.svelte';
	import HealthPanel from '#lib/system/HealthPanel.svelte';
	import JobList from '#lib/system/JobList.svelte';
	import LogPanel from '#lib/system/LogPanel.svelte';
	import ScheduleList from '#lib/system/ScheduleList.svelte';
	import ServiceReports from '#lib/system/ServiceReports.svelte';
	import SetupCheck from '#lib/system/SetupCheck.svelte';
	import ServicesCard from '#lib/system/ServicesCard.svelte';
	import { splitChecks } from '#lib/system/services.ts';
	import StatusCard from '#lib/system/StatusCard.svelte';
	import UpdatesCard from '#lib/system/UpdatesCard.svelte';
	import { resolve } from '$app/paths';
	import { onMount } from 'svelte';

	let status = $state<SystemStatus | null>(null);
	let error = $state<ApiError | null>(null);
	let loading = $state(true);
	/** The health checks: the services in their own list, the rest as "Zustand". */
	let report = $state<HealthReport | null>(null);
	let healthProblem = $state<string | null>(null);
	let checking = $state(false);
	/** Rises when the checks may have changed; they load again. */
	let healthVersion = $state(0);
	/** Rises when the jobs may have changed; schedules and jobs load again. */
	let jobsVersion = $state(0);

	async function load(): Promise<void> {
		loading = true;
		error = null;
		try {
			status = await getSystemStatus();
		} catch (cause) {
			error = cause instanceof ApiError ? cause : new ApiError(null);
		} finally {
			loading = false;
		}
	}

	/** Results are shared for 30 seconds; `refresh` checks now. */
	async function loadHealth(refresh = false): Promise<void> {
		checking = true;
		try {
			report = await getHealth(refresh);
			healthProblem = null;
		} catch (cause) {
			healthProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			checking = false;
		}
	}

	onMount(load);

	// Notice after a restore (AP-234), until it is closed. Kept per restore in this browser.
	const NOTICE_KEY = 'audioarr.restoreNotice';
	let dismissedAt = $state<string | null>(readDismissed());
	const restored = $derived(
		status?.restored && status.restored.at !== dismissedAt ? status.restored : null
	);

	function readDismissed(): string | null {
		try {
			return localStorage.getItem(NOTICE_KEY);
		} catch {
			return null;
		}
	}

	function dismissNotice(): void {
		if (!status?.restored) return;
		dismissedAt = status.restored.at;
		try {
			localStorage.setItem(NOTICE_KEY, status.restored.at);
		} catch {
			// Private mode: it shows again on the next visit, no harm.
		}
	}

	// After a restore the shared results are from before; check at once.
	let refreshedFor = '';
	$effect(() => {
		if (restored && restored.at !== refreshedFor) {
			refreshedFor = restored.at;
			healthVersion++;
		}
	});

	// `healthVersion` rises when something happened that changes the checks.
	$effect(() => {
		void healthVersion;
		void loadHealth(!!restored);
	});

	const split = $derived(splitChecks(report?.checks ?? []));

	// Failed jobs, imports and downloads change the checks; system events the backups.
	$effect(() =>
		reloadOnLive(
			() => {
				healthVersion++;
				jobsVersion++;
				void load();
			},
			{ kinds: ['system.', 'job.failed', 'import.', 'download.', 'download_client.', 'service.'] }
		)
	);

	// Jobs come and go every minute (downloads are polled), so the list follows on its own.
	$effect(() => {
		const timer = setInterval(() => jobsVersion++, 30_000);
		return () => clearInterval(timer);
	});
</script>

<PageHeader title={t('system.title')} />

<div class="uw-cards grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-6">
	{#if restored}
		<section
			class={[
				'grid gap-2 rounded-lg border bg-surface-raised px-4 py-3 text-sm',
				restored.error ? 'border-danger' : 'border-ok'
			]}
			role="status"
			aria-labelledby="restored-title"
		>
			<h2 id="restored-title" class="font-semibold">
				{restored.error ? t('system.restored.failedTitle') : t('system.restored.title')}
			</h2>
			<p>
				{#if restored.error}
					{t('system.restored.failed', { name: restored.backup, error: restored.error })}
				{:else if restored.safety_backup}
					{t('system.restored.body', { name: restored.backup, safety: restored.safety_backup })}
				{:else}
					{t('system.restored.bodyNoSafety', { name: restored.backup })}
				{/if}
			</p>
			<div class="flex flex-wrap gap-2">
				{#if !restored.error}
					<a
						href={resolve('/settings/connections')}
						class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken"
					>
						{t('system.restored.connections')}
					</a>
					<a
						href={resolve('/settings/library')}
						class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken"
					>
						{t('system.restored.library')}
					</a>
				{/if}
				<button
					type="button"
					onclick={dismissNotice}
					class="rounded-md px-3 py-1.5 text-fg-muted hover:bg-surface-sunken"
				>
					{t('system.restored.dismiss')}
				</button>
			</div>
		</section>
	{/if}

	<StatusCard {status} {error} {loading} onretry={load} />

	<UpdatesCard />

	<SetupCheck />

	<ServicesCard
		checks={split.services}
		loading={report === null}
		problem={report === null ? healthProblem : null}
		{checking}
		oncheck={() => loadHealth(true)}
	/>

	<ServiceReports />

	<HealthPanel
		checks={split.own}
		checkedAt={report?.checked_at ?? null}
		loading={report === null}
		problem={report === null ? healthProblem : null}
		{checking}
		oncheck={() => loadHealth(true)}
	/>

	<section
		id="jobs"
		class="grid scroll-mt-4 grid-cols-[minmax(0,1fr)] gap-4 rounded-lg border border-border bg-surface-raised px-4 py-4"
		aria-labelledby="jobs-title"
	>
		<div>
			<h2 id="jobs-title" class="font-semibold">{t('system.tasks')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('system.tasks.help')}</p>
		</div>
		<ScheduleList version={jobsVersion} onrun={() => jobsVersion++} />
		<JobList version={jobsVersion} onchange={() => healthVersion++} />
	</section>

	<BackupPanel
		pendingRestore={status?.pending_restore ?? null}
		canRestart={status?.can_restart ?? false}
		onchange={() => {
			healthVersion++;
			void load();
		}}
	/>

	<LogPanel />
</div>
