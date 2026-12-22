<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { restartNow, waitUntilBack, type SystemStatus } from '#lib/api/system.ts';
	import Card from '#lib/components/Card.svelte';
	import { durationParts } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	/**
	 * What runs: version, state of the database, since when, and whether ffmpeg is there. From
	 * here AudioARR can also be restarted, with a second click; the page then waits until it is
	 * back and loads anew.
	 */
	let {
		status,
		error,
		loading,
		onretry
	}: {
		/** `null` while it loads or could not be loaded (then `error` says why). */
		status: SystemStatus | null;
		error: ApiError | null;
		loading: boolean;
		onretry: () => void;
	} = $props();

	let confirming = $state(false);
	/** `waiting`: AudioARR restarts and the page loads anew once it is back. */
	let restarting = $state<'waiting' | 'timeout' | null>(null);
	let problem = $state('');

	const uptime = $derived(
		status
			? durationParts(status.uptime_seconds)
					.map((part) => t(part.key, { count: part.count }))
					.join(' ')
			: ''
	);

	async function restart(): Promise<void> {
		if (restarting === 'waiting') return;
		confirming = false;
		problem = '';
		restarting = 'waiting';
		try {
			await restartNow();
		} catch (cause) {
			restarting = null;
			problem = problemOf(cause).message ?? t('error.network');
			return;
		}
		if (await waitUntilBack()) window.location.reload();
		else restarting = 'timeout';
	}
</script>

{#snippet tool(label: string, available: boolean)}
	<div class="grid gap-0.5">
		<dt class="text-fg-muted">{label}</dt>
		<dd class={['font-medium', available ? 'text-ok' : 'text-danger']}>
			{available ? t('common.yes') : t('common.no')}
		</dd>
	</div>
{/snippet}

<Card title={t('system.status')}>
	{#snippet actions()}
		<a href="/api/docs" class="link" rel="external">{t('system.apiDocs')}</a>
	{/snippet}

	{#if status}
		<dl class="grid grid-cols-2 gap-x-8 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-5">
			<div class="grid gap-0.5">
				<dt class="text-fg-muted">{t('system.version')}</dt>
				<dd class="font-medium">{status.version}</dd>
			</div>
			<div class="grid gap-0.5">
				<dt class="text-fg-muted">{t('system.dbRevision')}</dt>
				<dd class="font-medium [overflow-wrap:anywhere]">{status.db_revision}</dd>
			</div>
			<div class="grid gap-0.5">
				<dt class="text-fg-muted">{t('system.uptime')}</dt>
				<dd class="font-medium">{uptime}</dd>
			</div>
			{@render tool(t('system.ffmpeg'), status.ffmpeg_available)}
			{@render tool(t('system.ffprobe'), status.ffprobe_available)}
		</dl>

		<div class="grid gap-2 border-t border-border pt-4 text-sm" aria-live="polite">
			{#if restarting === 'waiting'}
				<p class="text-fg-muted">{t('system.restart.working')}</p>
			{:else if restarting === 'timeout'}
				<p class="text-danger" role="alert">{t('system.restart.timeout')}</p>
			{:else if !status.can_restart}
				<p class="text-fg-muted">{t('system.restart.unavailable')}</p>
			{:else if confirming}
				<p class="text-warn">{t('system.restart.help')}</p>
				<div class="flex flex-wrap gap-2">
					<button
						type="button"
						onclick={restart}
						class="rounded-md bg-danger px-3 py-1.5 font-medium text-accent-fg"
					>
						{t('system.restart.confirm')}
					</button>
					<button
						type="button"
						onclick={() => (confirming = false)}
						class="rounded-md px-3 py-1.5 text-fg-muted hover:bg-surface-sunken"
					>
						{t('system.restart.keep')}
					</button>
				</div>
			{:else}
				<div class="flex flex-wrap items-center gap-3">
					<button
						type="button"
						onclick={() => (confirming = true)}
						class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken"
					>
						{t('system.restart')}
					</button>
					{#if problem}<p class="text-danger" role="alert">{problem}</p>{/if}
				</div>
			{/if}
		</div>
	{:else if error}
		<div class="grid justify-items-start gap-3" role="alert">
			<p class="text-danger">
				{error.status === null ? t('error.network') : t('error.http', { status: error.status })}
			</p>
			<button
				type="button"
				onclick={onretry}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if loading}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{/if}
</Card>
