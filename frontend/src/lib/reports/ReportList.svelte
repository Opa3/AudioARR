<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import { listReports, type Report, type ReportStatus } from '#lib/api/reports.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import ReportRow from './ReportRow.svelte';
	import { reportEvents } from './labels';

	/**
	 * Reports with a filter open / resolved / all. In the admin area everyone's reports (narrowed
	 * to the own ones on demand), in the request app only the own ones; the API filters too.
	 */
	let { area }: { area: 'admin' | 'app' } = $props();
	const admin = $derived(area === 'admin');

	type Filter = ReportStatus | 'all';
	const filters: readonly Filter[] = ['open', 'resolved', 'all'];

	let filter = $state<Filter>('open');
	let mine = $state(false);
	let reports = $state<Report[] | null>(null);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			reports = await listReports({
				status: filter === 'all' ? undefined : filter,
				mine: !admin || mine
			});
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void filter;
		void mine;
		void load();
	});

	$effect(() => reloadOnLive(load, { kinds: reportEvents }));
</script>

<section class="grid gap-3">
	<div class="flex flex-wrap items-center justify-end gap-3">
		{#if admin}
			<label class="inline-flex items-center gap-2 text-sm">
				<input type="checkbox" bind:checked={mine} class="size-4 accent-accent" />
				{t('reports.filter.mine')}
			</label>
		{/if}
		<div
			class="flex rounded-md border border-border text-sm"
			role="group"
			aria-label={t('reports.filter.label')}
		>
			{#each filters as choice (choice)}
				<button
					type="button"
					onclick={() => (filter = choice)}
					aria-pressed={filter === choice}
					class={[
						'px-3 py-1',
						filter === choice ? 'bg-accent-soft text-fg' : 'text-fg-muted hover:text-fg'
					]}
				>
					{t(`reports.filter.${choice}`)}
				</button>
			{/each}
		</div>
	</div>
	{#if problem}
		<div class="grid justify-items-start gap-3" role="alert">
			<p class="text-danger">{problem}</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if reports === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if reports.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{t(`reports.empty.${filter}`)}
		</p>
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each reports as report (report.id)}
				<ReportRow {report} {admin} />
			{/each}
		</ul>
	{/if}
</section>
