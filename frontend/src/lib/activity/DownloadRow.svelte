<script lang="ts">
	import { resolve } from '$app/paths';
	import type { Download } from '#lib/api/activity.ts';
	import {
		durationParts,
		formatBytes,
		formatDateTime,
		formatPercent,
		formatRelative
	} from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { downloadStageLabel, downloadStageTone } from '#lib/wishes/labels.ts';

	let { download, showBook = true }: { download: Download; showBook?: boolean } = $props();

	function duration(seconds: number): string {
		return durationParts(seconds)
			.map((part) => t(part.key, { count: part.count }))
			.join(' ');
	}

	const loading = $derived(
		['queued', 'downloading', 'stalled', 'paused', 'checking'].includes(download.stage)
	);
	const seeding = $derived(download.stage === 'seeding' || download.stage === 'completed');
	const facts = $derived(
		[
			download.size_bytes !== null ? formatBytes(download.size_bytes, i18n.locale) : null,
			download.ratio !== null
				? t('download.ratio', {
						ratio: new Intl.NumberFormat(i18n.locale, { maximumFractionDigits: 2 }).format(
							download.ratio
						)
					})
				: null,
			seeding && download.seeding_seconds !== null
				? download.min_seed_seconds
					? t('download.seededOf', {
							seeded: duration(download.seeding_seconds),
							minimum: duration(download.min_seed_seconds)
						})
					: t('download.seeded', { seeded: duration(download.seeding_seconds) })
				: null,
			seeding && download.seed_satisfied_at !== null && download.min_seed_seconds
				? t('download.seedSatisfied')
				: null,
			download.seed_satisfied_at === null && download.seed_deadline !== null && !download.removed_at
				? t('download.seedDeadline', {
						when: formatDateTime(download.seed_deadline, i18n.locale)
					})
				: null,
			t('download.started', { when: formatRelative(download.created_at, i18n.locale) })
		].filter((fact): fact is string => fact !== null)
	);
</script>

<li class="grid gap-1.5 px-4 py-3">
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
		{#if showBook && download.wish_id !== null}
			<a
				href={resolve('/wishes/[id]', { id: String(download.wish_id) })}
				class="font-medium hover:underline"
			>
				{download.book_title ?? download.name}
			</a>
		{:else if showBook}
			<span class="font-medium">{download.book_title ?? download.name}</span>
		{/if}
		<StatusBadge
			label={t(downloadStageLabel[download.stage])}
			tone={downloadStageTone[download.stage]}
		/>
		{#if download.freeleech_wedge}
			<StatusBadge label={t('download.wedge')} tone="ok" />
		{/if}
	</div>
	<p class="text-sm break-all text-fg-muted">{download.name}</p>
	{#if loading}
		<div class="flex items-center gap-2">
			<div
				class="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-sunken"
				role="progressbar"
				aria-label={t('download.progress')}
				aria-valuemin={0}
				aria-valuemax={100}
				aria-valuenow={Math.round(download.progress * 100)}
			>
				<div class="h-full bg-info" style:width={`${download.progress * 100}%`}></div>
			</div>
			<span class="w-10 text-right text-xs text-fg-muted tabular-nums">
				{formatPercent(download.progress, i18n.locale)}
			</span>
		</div>
	{/if}
	<p class="text-xs text-fg-muted">{facts.join(' · ')}</p>
	{#if download.seed_warning}
		<p class="text-sm text-warn" role="status">
			{t('mam.risk.title')}: {download.seed_warning}
		</p>
	{/if}
	{#if download.error}
		<p class="text-sm text-danger">{download.error}</p>
	{/if}
</li>
