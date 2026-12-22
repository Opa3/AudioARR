<script lang="ts">
	import { resolve } from '$app/paths';
	import type { HealthCheck } from '#lib/api/system.ts';
	import Card from '#lib/components/Card.svelte';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { toneText } from '#lib/wishes/labels.ts';
	import { checkName, checkStatusLabel, checkStatusTone } from './labels.ts';

	/**
	 * The services AudioARR talks to, one row each: the state, the version the service named and
	 * when AudioARR last asked it. A service that is not in order says why, in full, below its
	 * row. Services that are not set up come last, quiet, with a link to set them up.
	 */
	let {
		checks,
		loading,
		problem,
		checking,
		oncheck
	}: {
		/** The checks of the services, in the order to show them. */
		checks: HealthCheck[];
		/** The first answer is not there yet. */
		loading: boolean;
		problem: string | null;
		checking: boolean;
		oncheck: () => void;
	} = $props();

	const asked = $derived(checks.filter((check) => check.status !== 'skipped'));
	const notSetUp = $derived(checks.filter((check) => check.status === 'skipped'));
</script>

{#snippet checkedAt(iso: string)}
	<time datetime={iso} title={formatDateTime(iso, i18n.locale)}
		>{t('system.services.checked', { when: formatRelative(iso, i18n.locale) })}</time
	>
{/snippet}

<Card id="services" title={t('system.services')} text={t('system.services.help')} flush>
	{#snippet actions()}
		<a href={resolve('/settings/connections')} class="link">{t('system.services.manage')}</a>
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
		<ul class="grid grid-cols-[minmax(0,1fr)] divide-y divide-border">
			{#each asked as check (check.name)}
				{@const fine = check.status === 'ok'}
				<li
					class="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 px-4 py-2.5 text-sm sm:grid-cols-[minmax(0,11rem)_8.5rem_minmax(0,1fr)] sm:items-baseline"
				>
					<span class="font-medium [overflow-wrap:anywhere]">{checkName(check.name)}</span>
					<span>
						<StatusBadge
							label={t(checkStatusLabel[check.status])}
							tone={checkStatusTone[check.status]}
						/>
					</span>
					<span class="[overflow-wrap:anywhere] text-fg-muted">
						{#if fine && check.version}
							<span class="font-medium text-fg">{check.version}</span>
						{:else if fine}
							{check.message}
						{/if}
						{#if check.checked_at}
							{#if fine}·{/if}
							{@render checkedAt(check.checked_at)}
						{/if}
					</span>
					{#if !fine}
						<span
							class={[
								'[overflow-wrap:anywhere] sm:col-span-3',
								toneText[checkStatusTone[check.status]]
							]}
						>
							{check.message}
							{#if check.link}
								<a href={resolve(check.link as '/')} class="ml-1 link">{t('system.fix')}</a>
							{/if}
						</span>
					{/if}
				</li>
			{/each}
			{#each notSetUp as check (check.name)}
				<li
					class="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 px-4 py-2.5 text-sm text-fg-muted sm:grid-cols-[minmax(0,11rem)_8.5rem_minmax(0,1fr)] sm:items-baseline"
				>
					<span class="font-medium [overflow-wrap:anywhere]">{checkName(check.name)}</span>
					<span class="max-sm:hidden"></span>
					<span class="[overflow-wrap:anywhere]">
						{check.message}
						{#if check.link}
							<a href={resolve(check.link as '/')} class="ml-1 link">{t('system.services.setUp')}</a
							>
						{/if}
					</span>
				</li>
			{/each}
		</ul>
	{/if}
</Card>
