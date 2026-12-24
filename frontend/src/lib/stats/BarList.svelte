<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { fraction, type BarRow } from './figures.ts';

	// Ranked rows with a thin bar from one baseline, longest = largest value. One hue: the rows
	// are parts of one measure, the label says which is which.
	let { title, rows, empty }: { title: string; rows: BarRow[]; empty?: string } = $props();

	const max = $derived(Math.max(0, ...rows.map((row) => row.value)));
</script>

<!-- `minmax(0,1fr)` at every level: a long label is cut off instead of widening the bars. -->
<figure class="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2">
	<figcaption class="text-sm font-medium">{title}</figcaption>
	{#if rows.length === 0}
		<p class="text-sm text-fg-muted">{empty ?? t('stats.chart.empty')}</p>
	{:else}
		<ol class="grid grid-cols-[minmax(0,1fr)] gap-2.5">
			{#each rows as row (row.key)}
				<li class="grid grid-cols-[minmax(0,1fr)] gap-1">
					<div class="flex items-baseline justify-between gap-3 text-sm">
						<span class="min-w-0 truncate" title={row.label}>{row.label}</span>
						<span class="shrink-0 tabular-nums">{row.display}</span>
					</div>
					<div class="h-2">
						{#if row.value > 0}
							<div
								class="h-2 min-w-1 rounded-r-[4px] bg-accent"
								style:width={`${fraction(row.value, max) * 100}%`}
							></div>
						{/if}
					</div>
					{#if row.detail}
						<span class="text-xs text-fg-muted">{row.detail}</span>
					{/if}
				</li>
			{/each}
		</ol>
	{/if}
</figure>
