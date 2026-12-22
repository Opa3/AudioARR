<script lang="ts">
	import type { DiskFigures } from '#lib/api/stats.ts';
	import { formatBytes, formatPercent } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { CircleExclamationPoint, TriangleExclamationPoint } from '@lucide/svelte';
	import { diskTone, fraction } from './figures.ts';

	let { disk }: { disk: DiskFigures } = $props();

	const uses = $derived(disk.uses.map((use) => t(`stats.disk.use.${use}`)).join(' + '));
	const measured = $derived(
		disk.error === null && disk.total_bytes !== null && disk.used_bytes !== null
	);
	const share = $derived(measured ? fraction(disk.used_bytes ?? 0, disk.total_bytes ?? 0) : 0);
	const tone = $derived(measured ? diskTone(disk.used_bytes ?? 0, disk.total_bytes ?? 0) : 'ok');
</script>

<div class="grid gap-2">
	<div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
		<span class="text-sm font-medium">{uses}</span>
		{#if measured}
			<span class="text-sm tabular-nums">
				{t('stats.disk.free', {
					free: formatBytes(disk.free_bytes ?? 0, i18n.locale),
					total: formatBytes(disk.total_bytes ?? 0, i18n.locale)
				})}
			</span>
		{/if}
	</div>
	{#if measured}
		<div
			role="meter"
			aria-label={uses}
			aria-valuemin={0}
			aria-valuemax={100}
			aria-valuenow={Math.round(share * 100)}
			aria-valuetext={t('stats.disk.used', { percent: formatPercent(share, i18n.locale) })}
			class={[
				'h-2 overflow-hidden rounded-full',
				tone === 'danger' ? 'bg-danger/20' : tone === 'warn' ? 'bg-warn/20' : 'bg-accent/20'
			]}
		>
			<div
				class={[
					'h-full rounded-full',
					tone === 'danger' ? 'bg-danger' : tone === 'warn' ? 'bg-warn' : 'bg-accent'
				]}
				style:width={`${share * 100}%`}
			></div>
		</div>
		<div class="flex flex-wrap justify-between gap-x-3 text-xs text-fg-muted">
			<span>
				{t('stats.disk.usedOf', {
					used: formatBytes(disk.used_bytes ?? 0, i18n.locale),
					percent: formatPercent(share, i18n.locale)
				})}
			</span>
			{#if tone !== 'ok'}
				<span class={['flex items-center gap-1', tone === 'danger' ? 'text-danger' : 'text-warn']}>
					<TriangleExclamationPoint class="size-3.5" aria-hidden="true" />
					{t(tone === 'danger' ? 'stats.disk.full' : 'stats.disk.almostFull')}
				</span>
			{/if}
		</div>
		<span class="truncate text-xs text-fg-muted" title={disk.paths.join(', ')}>
			{disk.paths.join(', ')}
		</span>
	{:else}
		<p class="flex items-center gap-1.5 text-sm text-danger">
			<CircleExclamationPoint class="size-4 shrink-0" aria-hidden="true" />
			{disk.error ?? t('stats.disk.unknown')}
		</p>
	{/if}
</div>
