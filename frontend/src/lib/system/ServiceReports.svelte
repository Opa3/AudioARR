<script lang="ts">
	import { resolve } from '$app/paths';
	import { onMount } from 'svelte';
	import { problemOf } from '#lib/api/problems.ts';
	import { getServiceReports, type ServiceReports } from '#lib/api/system.ts';
	import Card from '#lib/components/Card.svelte';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { levelLabel, levelTone, reportView } from './services.ts';

	/**
	 * What Prowlarr, SABnzbd and qBittorrent say about themselves, in their words: the lines of
	 * their own checks and warnings. AudioARR asks when the page opens and nobody asked in the
	 * last ten minutes; "Jetzt prüfen" asks at once.
	 */
	let reports = $state<ServiceReports | null>(null);
	let problem = $state<string | null>(null);
	let asking = $state(false);

	const view = $derived(reports ? reportView(reports.services) : null);

	async function load(refresh = false): Promise<void> {
		asking = true;
		try {
			reports = await getServiceReports(refresh);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			asking = false;
		}
	}

	onMount(() => void load());
</script>

<Card id="reports" title={t('system.reports')} text={t('system.reports.help')}>
	{#snippet actions()}
		{#if reports}
			<span class="text-fg-muted">
				{t('system.reports.readAt')}
				<time datetime={reports.read_at} title={formatDateTime(reports.read_at, i18n.locale)}
					>{formatRelative(reports.read_at, i18n.locale)}</time
				>
			</span>
		{/if}
		<button
			type="button"
			onclick={() => load(true)}
			disabled={asking}
			class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
		>
			{asking ? t('system.checking') : t('system.checkNow')}
		</button>
	{/snippet}

	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
	{#if reports === null}
		{#if !problem}<p class="text-sm text-fg-muted">{t('common.loading')}</p>{/if}
	{:else if view && view.speaking.length === 0 && view.quiet.length === 0}
		<p class="text-sm text-fg-muted">
			{t('system.reports.none')}
			<a href={resolve('/settings/connections')} class="link">{t('system.reports.connect')}</a>
		</p>
	{:else if view}
		{#each view.speaking as report (report.kind)}
			<section class="grid gap-2" aria-label={report.name}>
				<div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
					<h3 class="font-medium">{report.name}</h3>
					{#if report.link}
						<a href={report.link} class="text-sm link" target="_blank" rel="external noreferrer"
							>{t('system.reports.open', { service: report.name })}</a
						>
					{/if}
				</div>
				{#if report.error !== null}
					<p class="text-sm [overflow-wrap:anywhere] text-danger">
						{t('system.reports.notAsked', { reason: report.error })}
					</p>
				{:else}
					<ul class="grid grid-cols-[minmax(0,1fr)] gap-2">
						{#each report.messages as line, index (index)}
							<li
								class="grid grid-cols-[minmax(0,1fr)] gap-x-3 gap-y-1 text-sm sm:grid-cols-[7rem_minmax(0,1fr)] sm:items-baseline"
							>
								<span
									><StatusBadge
										label={t(levelLabel[line.level])}
										tone={levelTone[line.level]}
									/></span
								>
								<span class="[overflow-wrap:anywhere]">
									{line.message}
									{#if line.at}
										<time
											class="whitespace-nowrap text-fg-muted"
											datetime={line.at}
											title={formatDateTime(line.at, i18n.locale)}
											>· {formatRelative(line.at, i18n.locale)}</time
										>
									{/if}
									{#if line.wiki_url}
										<a
											href={line.wiki_url}
											class="whitespace-nowrap link"
											target="_blank"
											rel="external noreferrer">{t('system.reports.more')}</a
										>
									{/if}
								</span>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/each}
		{#if view.quiet.length > 0}
			<p
				class={['text-sm text-fg-muted', view.speaking.length > 0 && 'border-t border-border pt-3']}
			>
				{t('system.reports.quiet', {
					services: view.quiet.map((report) => report.name).join(', ')
				})}
			</p>
		{/if}
	{/if}
</Card>
