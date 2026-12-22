<script lang="ts">
	import { resolve } from '$app/paths';
	import type { Report } from '#lib/api/reports.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { MessageSquare } from '@lucide/svelte';
	import { reasonLabel, statusLabel, statusTone } from './labels';

	/** One report in a list. `admin`: link into the admin area and show who reported it. */
	let { report, admin }: { report: Report; admin: boolean } = $props();

	const href = $derived(
		admin
			? resolve('/reports/[id]', { id: String(report.id) })
			: resolve('/app/reports/[id]', { id: String(report.id) })
	);
</script>

<li class="flex gap-3 px-4 py-3">
	<Cover url={report.book?.cover_url ?? null} size="sm" />
	<div class="grid min-w-0 flex-1 gap-1">
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<a {href} class="font-medium hover:underline">{report.title}</a>
			<StatusBadge label={t(statusLabel[report.status])} tone={statusTone[report.status]} />
		</div>
		<p class="text-sm">
			{t(reasonLabel[report.reason])}
			{#if report.text}<span class="text-fg-muted">· {report.text}</span>{/if}
		</p>
		<p class="flex flex-wrap items-center gap-x-1 text-xs text-fg-muted">
			{t('report.reported', { when: formatRelative(report.created_at, i18n.locale) })}
			{#if admin}{t('report.reportedBy', { name: report.reported_by })}{/if}
			{#if report.message_count > 0}
				<span
					class="inline-flex items-center gap-0.5"
					title={t('report.messageCount', { count: report.message_count })}
				>
					· <MessageSquare class="size-3.5" aria-hidden="true" />
					<span class="sr-only">{t('report.messageCount', { count: report.message_count })}</span>
					<span aria-hidden="true">{report.message_count}</span>
				</span>
			{/if}
		</p>
	</div>
</li>
