<script lang="ts">
	import { resolve } from '$app/paths';
	import { getMamStatus, refreshMam, type MamStatus } from '#lib/api/mam.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';

	/** Account, unsatisfied torrents and endangered downloads (UP-21, docs/mam.md). */
	let status = $state<MamStatus | null>(null);
	let problem = $state<string | null>(null);
	let refreshing = $state(false);

	async function run(request: () => Promise<MamStatus>): Promise<void> {
		try {
			status = await request();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function refresh(): Promise<void> {
		refreshing = true;
		await run(refreshMam);
		refreshing = false;
	}

	onMount(() => run(getMamStatus));

	const number = (value: number, digits = 0): string =>
		new Intl.NumberFormat(i18n.locale, {
			minimumFractionDigits: digits,
			maximumFractionDigits: digits
		}).format(value);

	const account = $derived(status?.account ?? null);
	const ratio = $derived.by(() => {
		if (!account) return null;
		if (account.ratio_infinite) return t('mam.status.ratioInfinite');
		return account.ratio === null ? null : number(account.ratio, 2);
	});
</script>

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby="mam-status-title"
>
	<header class="flex flex-wrap items-start justify-between gap-2 border-b border-border px-4 py-3">
		<div>
			<h2 id="mam-status-title" class="font-semibold">{t('mam.status.title')}</h2>
			{#if status?.checked_at}
				<p class="mt-0.5 text-sm text-fg-muted">
					{t('mam.status.checked', { when: formatRelative(status.checked_at, i18n.locale) })}
				</p>
			{/if}
		</div>
		{#if status?.configured}
			<button
				type="button"
				onclick={refresh}
				disabled={refreshing}
				class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50"
			>
				{refreshing ? t('mam.status.refreshing') : t('mam.status.refresh')}
			</button>
		{/if}
	</header>
	<div class="grid gap-4 px-4 py-4 text-sm">
		{#if problem}
			<p class="text-danger" role="alert">{problem}</p>
		{/if}
		{#if status}
			{#if !status.configured}
				<p class="text-fg-muted">{t('mam.status.noSession')}</p>
			{:else if status.error}
				<p class="text-danger" role="alert">{status.error}</p>
			{:else if !account}
				<p class="text-fg-muted">{t('mam.status.notRead')}</p>
			{/if}

			<dl class="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
				{#if account}
					<dt class="text-fg-muted">{t('mam.status.user')}</dt>
					<dd>
						{account.username}{account.class_name ? ` (${account.class_name})` : ''}
					</dd>
					{#if ratio !== null}
						<dt class="text-fg-muted">{t('mam.status.ratio')}</dt>
						<dd class={status.ratio_low ? 'text-warn' : undefined}>
							{ratio}
							{#if status.ratio_low && status.min_ratio !== null}
								· {t('mam.status.ratioLow', { minimum: number(status.min_ratio, 2) })}
							{/if}
						</dd>
					{/if}
					{#if account.bonus_points !== null}
						<dt class="text-fg-muted">{t('mam.status.bonus')}</dt>
						<dd class={account.bonus_points >= account.bonus_cap * 0.95 ? 'text-warn' : undefined}>
							{t('mam.status.bonusOf', {
								points: number(account.bonus_points),
								cap: number(account.bonus_cap)
							})}
						</dd>
					{/if}
					{#if account.wedges !== null}
						<dt class="text-fg-muted">{t('mam.status.wedges')}</dt>
						<dd>{number(account.wedges)}</dd>
					{/if}
					{#if account.hit_and_runs}
						<dt class="text-fg-muted">{t('mam.status.hitAndRuns')}</dt>
						<dd class="text-danger">{number(account.hit_and_runs)}</dd>
					{/if}
					{#if account.vip_until}
						<dt class="text-fg-muted">{t('mam.status.vipUntil')}</dt>
						<dd>{account.vip_until}</dd>
					{/if}
				{/if}
				<dt class="text-fg-muted">{t('mam.status.unsatisfied')}</dt>
				<dd class={status.unsatisfied.paused ? 'text-warn' : undefined}>
					{t('mam.status.unsatisfiedOf', {
						count: number(status.unsatisfied.count),
						limit: number(status.unsatisfied.limit)
					})}
					{#if !status.unsatisfied.from_account}
						({t('mam.status.ownDownloads')})
					{/if}
					{#if status.unsatisfied.paused}
						· {t('mam.status.paused')}
					{/if}
				</dd>
			</dl>

			<div class="grid gap-2">
				<h3 class="font-semibold">{t('mam.risk.title')}</h3>
				{#if status.at_risk.length === 0}
					<p class="text-fg-muted">{t('mam.risk.none')}</p>
				{:else}
					<ul class="grid gap-2">
						{#each status.at_risk as risk (risk.download_id)}
							<li class="rounded-md border border-border px-3 py-2">
								{#if risk.wish_id !== null}
									<a
										href={resolve('/wishes/[id]', { id: String(risk.wish_id) })}
										class="font-medium break-all hover:underline"
									>
										{risk.name}
									</a>
								{:else}
									<span class="font-medium break-all">{risk.name}</span>
								{/if}
								<p class="text-warn">{risk.warning}</p>
								{#if risk.deadline}
									<p class="text-xs text-fg-muted">
										{t('mam.risk.deadline', { when: formatDateTime(risk.deadline, i18n.locale) })}
									</p>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/if}
	</div>
</section>
