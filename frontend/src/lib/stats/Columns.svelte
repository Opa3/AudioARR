<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { fraction } from './figures.ts';

	// Columns over time from one baseline, one per series side by side (never stacked: what was
	// loaded and what was sent make no sum). Hover and focus show a column's values, the legend
	// names the series, and the table below has every number.
	let {
		title,
		columns,
		series,
		format,
		top,
		extra
	}: {
		title: string;
		columns: { key: string; short: string; long: string; values: number[] }[];
		series: { key: string; label: string; mark: string }[];
		format: (value: number) => string;
		/** The top of the scale; zero: nothing to draw. */
		top: number;
		/** One more column of the table, worked out of the values. */
		extra?: { label: string; value: (values: number[]) => string };
	} = $props();

	const grid = $derived(`repeat(${columns.length}, minmax(0, 1fr))`);
	const empty = $derived(columns.every((column) => column.values.every((value) => value === 0)));
	/** Every nth column is named, counted from the newest. */
	const step = $derived(columns.length > 16 ? 7 : 1);
	let active = $state<number | null>(null);

	function spoken(column: { long: string; values: number[] }): string {
		const parts = series.map((entry, index) => `${entry.label} ${format(column.values[index])}`);
		return `${column.long}: ${parts.join(', ')}`;
	}
</script>

<figure class="grid min-w-0 content-start gap-3">
	<figcaption class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
		<span class="text-sm font-medium">{title}</span>
		{#if series.length > 1}
			<ul class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted">
				{#each series as entry (entry.key)}
					<li class="flex items-center gap-1.5">
						<span class={['size-2.5 rounded-[2px]', entry.mark]} aria-hidden="true"></span>
						{entry.label}
					</li>
				{/each}
			</ul>
		{/if}
	</figcaption>

	{#if empty || top === 0}
		<p class="text-sm text-fg-muted">{t('stats.chart.empty')}</p>
	{:else}
		<div class="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
			<div
				class="flex h-36 flex-col justify-between text-right text-xs text-fg-muted tabular-nums"
				aria-hidden="true"
			>
				<span class="-translate-y-1/2">{format(top)}</span>
				<span>{format(top / 2)}</span>
				<span class="translate-y-1/2">{format(0)}</span>
			</div>
			<div class="relative h-36 border-t border-b border-border">
				<div class="absolute inset-x-0 top-1/2 border-t border-border" aria-hidden="true"></div>
				<div
					class="absolute inset-0 grid items-end gap-1"
					style:grid-template-columns={grid}
					role="list"
					aria-label={title}
				>
					{#each columns as column, index (column.key)}
						<!-- Focusable, so the keyboard gets the same tooltip as the pointer. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
						<div
							role="listitem"
							tabindex="0"
							aria-label={spoken(column)}
							class="relative flex h-full items-end justify-center gap-[2px] rounded-sm outline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
							onpointerenter={() => (active = index)}
							onpointerleave={() => (active = null)}
							onfocus={() => (active = index)}
							onblur={() => (active = null)}
						>
							{#each column.values as value, part (series[part].key)}
								<span
									class={[
										'max-w-4 min-w-0 flex-1 rounded-t-[4px] transition-opacity',
										series[part].mark,
										value > 0 && 'min-h-[2px]',
										active !== null && active !== index && 'opacity-60'
									]}
									style:height={`${fraction(value, top) * 100}%`}
								></span>
							{/each}
							{#if active === index}
								<span
									class={[
										'pointer-events-none absolute bottom-full z-10 mb-1 grid gap-0.5 rounded-md border border-border bg-surface-raised px-2.5 py-1.5 text-xs whitespace-nowrap shadow-sm',
										index < columns.length / 4
											? 'left-0'
											: index >= (columns.length * 3) / 4
												? 'right-0'
												: 'left-1/2 -translate-x-1/2'
									]}
									aria-hidden="true"
								>
									<span class="text-fg-muted">{column.long}</span>
									{#each series as entry, part (entry.key)}
										<span class="flex items-center justify-between gap-3">
											<span class="flex items-center gap-1.5 text-fg-muted">
												<span class={['h-0.5 w-3 rounded-full', entry.mark]}></span>
												{entry.label}
											</span>
											<strong class="font-semibold tabular-nums"
												>{format(column.values[part])}</strong
											>
										</span>
									{/each}
								</span>
							{/if}
						</div>
					{/each}
				</div>
			</div>
			<span></span>
			<div
				class="grid gap-1 pt-1 text-center text-xs text-fg-muted"
				style:grid-template-columns={grid}
				aria-hidden="true"
			>
				{#each columns as column, index (column.key)}
					<span
						class={[
							'flex justify-center whitespace-nowrap',
							(columns.length - 1 - index) % step !== 0 && 'invisible',
							step === 1 && (columns.length - 1 - index) % 3 !== 0 && 'max-sm:invisible'
						]}
					>
						{column.short}
					</span>
				{/each}
			</div>
		</div>
	{/if}

	<details class="text-sm">
		<summary class="cursor-pointer text-fg-muted hover:text-fg">{t('stats.chart.table')}</summary>
		<div class="mt-2 overflow-x-auto">
			<table class="w-full max-w-xl text-left">
				<thead class="text-xs text-fg-muted">
					<tr>
						<th scope="col" class="py-1 pr-3 font-medium">{t('stats.chart.when')}</th>
						{#each series as entry (entry.key)}
							<th scope="col" class="py-1 pr-3 text-right font-medium">{entry.label}</th>
						{/each}
						{#if extra}
							<th scope="col" class="py-1 text-right font-medium">{extra.label}</th>
						{/if}
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each columns as column (column.key)}
						<tr>
							<td class="py-1 pr-3 whitespace-nowrap">{column.long}</td>
							{#each column.values as value, part (series[part].key)}
								<td class="py-1 pr-3 text-right whitespace-nowrap tabular-nums">{format(value)}</td>
							{/each}
							{#if extra}
								<td class="py-1 text-right tabular-nums">{extra.value(column.values)}</td>
							{/if}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</details>
</figure>
