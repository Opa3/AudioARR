<script lang="ts">
	import { resolve } from '$app/paths';
	import type { HealthCheck } from '#lib/api/system.ts';
	import Card from '#lib/components/Card.svelte';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { checkName, checkStatusLabel, checkStatusTone } from './labels.ts';
	import { worstStatus } from './services.ts';

	/**
	 * How AudioARR itself is doing: database, tools, space, jobs, imports, downloads, messages,
	 * backups. The services have their own list (`ServicesCard`).
	 */
	let {
		checks,
		checkedAt,
		loading,
		problem,
		checking,
		oncheck
	}: {
		/** The checks that are no service. */
		checks: HealthCheck[];
		/** When the checks ran. */
		checkedAt: string | null;
		/** The first answer is not there yet. */
		loading: boolean;
		problem: string | null;
		checking: boolean;
		oncheck: () => void;
	} = $props();

	const status = $derived(worstStatus(checks));
</script>

<Card id="health" title={t('system.health')} text={t('system.health.help')} flush>
	{#snippet badge()}
		{#if !loading && !problem}
			<StatusBadge label={t(checkStatusLabel[status])} tone={checkStatusTone[status]} />
		{/if}
	{/snippet}
	{#snippet actions()}
		{#if checkedAt}
			<time
				class="text-fg-muted"
				datetime={checkedAt}
				title={formatDateTime(checkedAt, i18n.locale)}
			>
				{t('system.checkedAt', { when: formatRelative(checkedAt, i18n.locale) })}
			</time>
		{/if}
		<button
			type="button"
			onclick={oncheck}
			disabled={checking}
			class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
		>
			{checking ? t('system.checking') : t('system.checkNow')}
		</button>
	{/snippet}

	{#if problem}
		<p class="px-4 py-4 text-sm text-danger" role="alert">{problem}</p>
	{:else if loading}
		<p class="px-4 py-4 text-sm text-fg-muted">{t('common.loading')}</p>
	{:else}
		<ul class="divide-y divide-border">
			{#each checks as check (check.name)}
				<li
					class="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 px-4 py-2.5 text-sm sm:grid-cols-[minmax(0,11rem)_8.5rem_minmax(0,1fr)] sm:items-baseline"
				>
					<span class="font-medium [overflow-wrap:anywhere]">{checkName(check.name)}</span>
					<span>
						{#if check.status !== 'skipped'}
							<StatusBadge
								label={t(checkStatusLabel[check.status])}
								tone={checkStatusTone[check.status]}
							/>
						{/if}
					</span>
					<span class={['[overflow-wrap:anywhere]', check.status === 'skipped' && 'text-fg-muted']}>
						{check.message}
						{#if check.link && check.status !== 'ok'}
							<a href={resolve(check.link as '/')} class="ml-1 link">{t('system.fix')}</a>
						{/if}
					</span>
				</li>
			{/each}
		</ul>
	{/if}
</Card>
