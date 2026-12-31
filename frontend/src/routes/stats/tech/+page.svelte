<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import { getStats, type DiskTrend, type Stats } from '#lib/api/stats.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { durationParts, formatBytes, formatShare } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Columns from '#lib/stats/Columns.svelte';
	import StatTile from '#lib/stats/StatTile.svelte';
	import StatsTabs from '#lib/stats/StatsTabs.svelte';
	import {
		byteCeiling,
		dayLong,
		dayShort,
		forecast,
		formatCount,
		formatRatio,
		monthLong,
		monthShort,
		ratioOf
	} from '#lib/stats/figures.ts';
	import { RefreshCw } from '@lucide/svelte';
	import { onMount } from 'svelte';

	type Span = 'days' | 'weeks' | 'months';

	let stats = $state<Stats | null>(null);
	let problem = $state<string | null>(null);
	let loading = $state(true);
	let span = $state<Span>('days');

	async function load(): Promise<void> {
		loading = true;
		try {
			stats = await getStats();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		void load();
	});

	const locale = $derived(i18n.locale);
	const count = (value: number) => formatCount(value, locale);
	const bytes = (value: number) => formatBytes(value, locale);
	const ratio = (value: number | null) => (value === null ? '–' : formatRatio(value, locale));
	const duration = (seconds: number) =>
		durationParts(seconds)
			.map((part) => t(part.key, { count: count(part.count) }))
			.join(' ');

	const spans = $derived([
		{ value: 'days' as const, label: t('stats.transfer.days') },
		{ value: 'weeks' as const, label: t('stats.transfer.weeks') },
		{ value: 'months' as const, label: t('stats.transfer.months') }
	]);
	const moved = $derived(stats?.transfers[span] ?? null);

	const columns = $derived(
		(moved?.points ?? []).map((point) => {
			const values = [point.downloaded_bytes, point.uploaded_bytes];
			if (span === 'months') {
				const month = point.start.slice(0, 7);
				return {
					key: point.start,
					short: monthShort(month, locale),
					long: monthLong(month, locale),
					values
				};
			}
			const long = dayLong(point.start, locale);
			return {
				key: point.start,
				short: dayShort(point.start, locale),
				long: span === 'weeks' ? t('stats.transfer.week', { day: long }) : long,
				values
			};
		})
	);
	const series = $derived([
		{ key: 'down', label: t('stats.transfer.downloaded'), mark: 'bg-chart-1' },
		{ key: 'up', label: t('stats.transfer.uploaded'), mark: 'bg-chart-2' }
	]);
	const transferTop = $derived(byteCeiling(Math.max(0, ...columns.flatMap((c) => c.values))));

	const parts = $derived([
		{
			title: t('stats.transfer.categories'),
			head: t('stats.transfer.category'),
			rows: (moved?.categories ?? []).map((entry) => ({
				key: `${entry.client}:${entry.category}`,
				label: `${entry.client === 'sabnzbd' ? 'SABnzbd' : 'qBittorrent'} · ${entry.category}`,
				moved: entry
			}))
		},
		{
			title: t('stats.transfer.indexers'),
			head: t('stats.col.indexer'),
			rows: (moved?.indexers ?? []).map((entry) => ({
				key: entry.name ?? '',
				label: entry.name ?? t('stats.downloads.unknownIndexer'),
				moved: entry
			}))
		}
	]);

	function diskName(path: string): string {
		const disk = stats?.disks.find((entry) => entry.paths[0] === path);
		return disk?.uses.map((use) => t(`stats.disk.use.${use}`)).join(' + ') ?? path;
	}

	function outlook(trend: DiskTrend): string {
		const found = forecast(trend);
		switch (found.kind) {
			case 'measuring':
				return t('stats.trend.measuring', {
					day: trend.forecast_from ? dayLong(trend.forecast_from, locale) : '–'
				});
			case 'steady':
				return t('stats.trend.steady');
			case 'shrinking':
				return t('stats.trend.shrinking', { size: bytes(found.perWeek) });
			case 'growing': {
				const size = bytes(found.perWeek);
				if (found.days === null) return t('stats.trend.farOff', { size });
				if (found.days === 0) return t('stats.trend.now', { size });
				if (found.days === 1) return t('stats.trend.tomorrow', { size });
				return t('stats.trend.days', { size, count: count(found.days) });
			}
		}
	}

	const card =
		'grid grid-cols-[minmax(0,1fr)] content-start gap-5 rounded-lg border border-border bg-surface-raised px-4 py-4 transition-opacity';
</script>

<PageHeader title={t('stats.title')}>
	{#snippet actions()}
		<button
			type="button"
			onclick={load}
			disabled={loading}
			class="flex items-center gap-2 rounded-md border border-border bg-surface-raised px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-60"
		>
			<RefreshCw class={['size-4', loading && 'animate-spin']} aria-hidden="true" />
			{t('stats.refresh')}
		</button>
	{/snippet}
</PageHeader>

<div class="grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-6 uw:max-w-none">
	<StatsTabs />

	{#if problem && !stats}
		<p role="alert" class="rounded-lg border border-border bg-surface-raised px-4 py-6 text-danger">
			{problem}
		</p>
	{:else if !stats || !moved}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else}
		<div class="uw-cards grid grid-cols-[minmax(0,1fr)] gap-6 [--uw-card:48rem]">
			<section class={[card, loading && 'opacity-60']} aria-labelledby="transfer-title">
				<div class="flex flex-wrap items-end justify-between gap-3">
					<div class="min-w-0">
						<h2 id="transfer-title" class="font-semibold">{t('stats.transfer.title')}</h2>
						<p class="mt-0.5 text-sm text-fg-muted">
							{stats.transfers.since
								? t('stats.transfer.since', { day: dayLong(stats.transfers.since, locale) })
								: t('stats.transfer.none')}
						</p>
					</div>
					<div class="w-full sm:w-80">
						<Segmented
							label={t('stats.transfer.span')}
							value={span}
							options={spans}
							onchange={(value) => (span = value)}
						/>
					</div>
				</div>

				<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
					<StatTile label={t('stats.transfer.downloaded')} value={bytes(moved.downloaded_bytes)} />
					<StatTile label={t('stats.transfer.uploaded')} value={bytes(moved.uploaded_bytes)} />
					<StatTile label={t('stats.transfer.ratio')} value={ratio(ratioOf(moved))} />
				</div>

				<Columns
					title={t('stats.transfer.chart')}
					{columns}
					{series}
					format={bytes}
					top={transferTop}
					extra={{
						label: t('stats.transfer.ratio'),
						value: ([down, up]) => ratio(ratioOf({ downloaded_bytes: down, uploaded_bytes: up }))
					}}
				/>

				{#if moved.categories.length > 0}
					<div class="grid gap-6 md:grid-cols-2">
						{#each parts as part (part.title)}
							<div class="grid content-start gap-2">
								<h3 class="text-sm font-semibold">{part.title}</h3>
								<div class="overflow-x-auto">
									<table class="w-full text-left text-sm">
										<thead class="text-xs text-fg-muted">
											<tr>
												<th scope="col" class="py-1 pr-3 font-medium">{part.head}</th>
												<th scope="col" class="py-1 pr-3 text-right font-medium"
													>{t('stats.transfer.downloaded')}</th
												>
												<th scope="col" class="py-1 text-right font-medium"
													>{t('stats.transfer.uploaded')}</th
												>
											</tr>
										</thead>
										<tbody class="divide-y divide-border">
											{#each part.rows as row (row.key)}
												<tr>
													<td class="py-1.5 pr-3 break-words">{row.label}</td>
													<td class="py-1.5 pr-3 text-right whitespace-nowrap tabular-nums">
														{bytes(row.moved.downloaded_bytes)}
													</td>
													<td class="py-1.5 text-right whitespace-nowrap tabular-nums">
														{bytes(row.moved.uploaded_bytes)}
													</td>
												</tr>
											{/each}
										</tbody>
									</table>
								</div>
							</div>
						{/each}
					</div>
				{/if}
			</section>

			<section class={[card, loading && 'opacity-60']} aria-labelledby="quality-title">
				<div>
					<h2 id="quality-title" class="font-semibold">{t('stats.quality.title')}</h2>
					<p class="mt-0.5 text-sm text-fg-muted">{t('stats.quality.help')}</p>
				</div>
				{#if stats.downloads.indexers.length === 0}
					<p class="text-sm text-fg-muted">{t('stats.downloads.none')}</p>
				{:else}
					<div class="overflow-x-auto">
						<table class="w-full text-left text-sm">
							<thead class="text-xs text-fg-muted">
								<tr>
									<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.indexer')}</th>
									<th scope="col" class="py-1 pr-3 text-right font-medium"
										>{t('stats.quality.downloads')}</th
									>
									<th scope="col" class="py-1 pr-3 text-right font-medium"
										>{t('stats.quality.success')}</th
									>
									<th scope="col" class="hidden py-1 pr-3 text-right font-medium sm:table-cell"
										>{t('stats.quality.failed')}</th
									>
									<th scope="col" class="py-1 pr-3 text-right font-medium"
										>{t('stats.quality.duration')}</th
									>
									<th scope="col" class="hidden py-1 text-right font-medium sm:table-cell"
										>{t('stats.col.size')}</th
									>
								</tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each stats.downloads.indexers as share (share.name ?? '')}
									<tr>
										<td class="py-1.5 pr-3 break-words">
											{share.name ?? t('stats.downloads.unknownIndexer')}
										</td>
										<td class="py-1.5 pr-3 text-right tabular-nums">{count(share.downloads)}</td>
										<td class="py-1.5 pr-3 text-right tabular-nums">
											{share.success_rate === null ? '–' : formatShare(share.success_rate, locale)}
										</td>
										<td class="hidden py-1.5 pr-3 text-right tabular-nums sm:table-cell">
											{count(share.failed)}
										</td>
										<td class="py-1.5 pr-3 text-right whitespace-nowrap tabular-nums">
											{share.median_seconds === null ? '–' : duration(share.median_seconds)}
										</td>
										<td
											class="hidden py-1.5 text-right whitespace-nowrap tabular-nums sm:table-cell"
										>
											{bytes(share.size_bytes)}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
			</section>

			<section class={[card, loading && 'opacity-60']} aria-labelledby="trend-title">
				<div>
					<h2 id="trend-title" class="font-semibold">{t('stats.trend.title')}</h2>
					<p class="mt-0.5 text-sm text-fg-muted">{t('stats.trend.help')}</p>
				</div>
				{#if stats.storage.length === 0}
					<p class="text-sm text-fg-muted">{t('stats.disk.unknown')}</p>
				{/if}
				{#each stats.storage as trend (trend.path)}
					<div class="grid min-w-0 gap-2">
						<p class="text-sm">
							<span class="font-semibold">{diskName(trend.path)}:</span>
							{outlook(trend)}
						</p>
						<Columns
							title={t('stats.trend.chart', { total: bytes(trend.total_bytes) })}
							columns={trend.points.map((point) => ({
								key: point.day,
								short: dayShort(point.day, locale),
								long: dayLong(point.day, locale),
								values: [point.used_bytes]
							}))}
							series={[{ key: 'used', label: t('stats.trend.used'), mark: 'bg-chart-1' }]}
							format={bytes}
							top={trend.total_bytes}
						/>
					</div>
				{/each}
			</section>
		</div>
	{/if}
</div>
