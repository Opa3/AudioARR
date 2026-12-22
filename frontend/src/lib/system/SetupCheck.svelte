<script lang="ts">
	import { resolve } from '$app/paths';
	import { onMount } from 'svelte';
	import { problemOf } from '#lib/api/problems.ts';
	import { getSetupCheck, runSetupCheck, type SetupCheck } from '#lib/api/system.ts';
	import Card from '#lib/components/Card.svelte';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { checkStatusLabel, checkStatusTone } from './labels.ts';
	import { areaTitle, areaViews, problemCount } from './setupCheck.ts';

	/**
	 * "Einrichtung prüfen": one click looks at the whole set-up and says what does not fit. The
	 * connections, the categories in the download clients and the folders. It changes nothing.
	 * The last result stays until AudioARR restarts.
	 */
	let result = $state<SetupCheck | null>(null);
	let problem = $state<string | null>(null);
	let running = $state(false);
	let loaded = $state(false);

	const views = $derived(result ? areaViews(result) : []);
	const counts = $derived(result ? problemCount(result) : { errors: 0, warnings: 0 });

	async function run(): Promise<void> {
		running = true;
		try {
			result = await runSetupCheck();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			running = false;
		}
	}

	onMount(async () => {
		try {
			result = await getSetupCheck();
		} catch {
			// Nothing to show yet: the button is there.
		} finally {
			loaded = true;
		}
	});
</script>

<Card id="setup" title={t('system.setup')} text={t('system.setup.help')} flush>
	{#snippet badge()}
		{#if result}
			<StatusBadge
				label={t(checkStatusLabel[result.status])}
				tone={checkStatusTone[result.status]}
			/>
		{/if}
	{/snippet}
	{#snippet actions()}
		{#if result}
			<time
				class="text-fg-muted"
				datetime={result.checked_at}
				title={formatDateTime(result.checked_at, i18n.locale)}
			>
				{t('system.checkedAt', { when: formatRelative(result.checked_at, i18n.locale) })}
			</time>
		{/if}
		<button
			type="button"
			onclick={run}
			disabled={running}
			class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
		>
			{running
				? t('system.setup.running')
				: result
					? t('system.setup.again')
					: t('system.setup.run')}
		</button>
	{/snippet}

	{#if problem}
		<p class="px-4 py-4 text-sm text-danger" role="alert">{problem}</p>
	{/if}
	{#if running && !result}
		<p class="px-4 py-4 text-sm text-fg-muted" role="status">{t('system.setup.runningHelp')}</p>
	{:else if result}
		<p
			class={[
				'border-b border-border px-4 py-3 text-sm',
				counts.errors > 0 ? 'text-danger' : counts.warnings > 0 ? 'text-warn' : 'text-ok'
			]}
			role="status"
		>
			{#if counts.errors + counts.warnings === 0}
				{t('system.setup.allFine')}
			{:else}
				{t('system.setup.summary', { errors: counts.errors, warnings: counts.warnings })}
			{/if}
		</p>
		{#each views as view (view.area)}
			<section aria-labelledby={`setup-${view.area}`}>
				<h3
					id={`setup-${view.area}`}
					class="border-b border-border bg-surface-sunken px-4 py-2 text-xs font-semibold tracking-wide text-fg-muted uppercase"
				>
					{t(areaTitle[view.area])}
				</h3>
				<ul class="divide-y divide-border">
					{#each view.findings as finding (finding.id)}
						<li
							class="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 px-4 py-2.5 text-sm sm:grid-cols-[minmax(0,11rem)_8.5rem_minmax(0,1fr)] sm:items-baseline"
						>
							<span class="font-medium [overflow-wrap:anywhere]">{finding.subject}</span>
							<span>
								{#if finding.status !== 'skipped'}
									<StatusBadge
										label={t(checkStatusLabel[finding.status])}
										tone={checkStatusTone[finding.status]}
									/>
								{/if}
							</span>
							<span
								class={[
									'grid gap-1 [overflow-wrap:anywhere]',
									finding.status === 'skipped' && 'text-fg-muted'
								]}
							>
								<span>
									{finding.message}
									{#if finding.link && finding.status !== 'ok' && finding.status !== 'skipped'}
										<a href={resolve(finding.link as '/')} class="ml-1 link">{t('system.fix')}</a>
									{/if}
								</span>
								{#if finding.hint}
									<span class="text-fg-muted">{finding.hint}</span>
								{/if}
								{#if finding.examples.length > 0}
									<span class="text-fg-muted">
										{t('system.setup.examples', { names: finding.examples.join(' · ') })}
									</span>
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			</section>
		{/each}
	{:else if loaded}
		<p class="px-4 py-4 text-sm text-fg-muted">{t('system.setup.intro')}</p>
	{/if}
</Card>
