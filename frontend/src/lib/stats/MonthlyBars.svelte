<script lang="ts">
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { fraction, monthLong, monthShort, niceCeiling } from './figures.ts';

	// One series per chart (no legend: the title names it). Columns grow from one baseline,
	// the highest one carries its value, hover and focus show every other one, and the table
	// below has them all.
	let {
		title,
		months,
		format
	}: {
		title: string;
		months: { month: string; value: number }[];
		format: (value: number) => string;
	} = $props();

	const top = $derived(niceCeiling(Math.max(0, ...months.map((entry) => entry.value))));
	const highest = $derived(
		months.reduce((best, entry, index) => (entry.value > months[best].value ? index : best), 0)
	);
	const empty = $derived(top === 0);
	const columns = $derived(`repeat(${months.length}, minmax(0, 1fr))`);
	let active = $state<number | null>(null);
</script>

<figure class="grid min-w-0 content-start gap-2">
	<figcaption class="text-sm font-medium">{title}</figcaption>

	{#if empty}
		<p class="text-sm text-fg-muted">{t('stats.chart.empty')}</p>
	{:else}
		<div class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
			<!-- Scale: the top line and the baseline, in muted ink. -->
			<div class="flex h-32 flex-col justify-between text-right text-xs text-fg-muted tabular-nums">
				<span class="-translate-y-1/2">{format(top)}</span>
				<span class="translate-y-1/2">{format(0)}</span>
			</div>
			<div class="relative h-32 border-t border-b border-border">
				<div
					class="absolute inset-0 grid items-end gap-1"
					style:grid-template-columns={columns}
					role="list"
					aria-label={title}
				>
					{#each months as entry, index (entry.month)}
						{@const share = fraction(entry.value, top)}
						<!-- Focusable, so the keyboard gets the same tooltip as the pointer. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
						<div
							role="listitem"
							tabindex="0"
							aria-label={`${monthLong(entry.month, i18n.locale)}: ${format(entry.value)}`}
							class="group relative flex h-full items-end justify-center rounded-sm outline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
							onpointerenter={() => (active = index)}
							onpointerleave={() => (active = null)}
							onfocus={() => (active = index)}
							onblur={() => (active = null)}
						>
							{#if entry.value > 0}
								<span
									class={[
										'w-full max-w-6 rounded-t-[4px] bg-accent transition-opacity',
										active !== null && active !== index && 'opacity-60'
									]}
									style:height={`${share * 100}%`}
								></span>
							{/if}
							{#if index === highest && active === null}
								<span
									class="pointer-events-none absolute left-1/2 -translate-x-1/2 text-xs font-medium whitespace-nowrap tabular-nums"
									style:bottom={`calc(${share * 100}% + 2px)`}
									aria-hidden="true">{format(entry.value)}</span
								>
							{/if}
							{#if active === index}
								<span
									class={[
										'pointer-events-none absolute bottom-full z-10 mb-1 grid rounded-md border border-border bg-surface-raised px-2 py-1 text-xs whitespace-nowrap shadow-sm',
										index < 3
											? 'left-0'
											: index > months.length - 4
												? 'right-0'
												: 'left-1/2 -translate-x-1/2'
									]}
									aria-hidden="true"
								>
									<strong class="font-semibold tabular-nums">{format(entry.value)}</strong>
									<span class="text-fg-muted">{monthLong(entry.month, i18n.locale)}</span>
								</span>
							{/if}
						</div>
					{/each}
				</div>
			</div>
			<span></span>
			<div
				class="grid gap-1 pt-1 text-center text-xs text-fg-muted"
				style:grid-template-columns={columns}
				aria-hidden="true"
			>
				{#each months as entry, index (entry.month)}
					<!-- Every third month on small screens, so the names do not run into each other. -->
					<span class={['truncate', (months.length - 1 - index) % 3 !== 0 && 'max-sm:invisible']}>
						{monthShort(entry.month, i18n.locale)}
					</span>
				{/each}
			</div>
		</div>
	{/if}

	<details class="text-sm">
		<summary class="cursor-pointer text-fg-muted hover:text-fg">{t('stats.chart.table')}</summary>
		<table class="mt-2 w-full max-w-sm text-left">
			<thead class="text-xs text-fg-muted">
				<tr>
					<th scope="col" class="py-1 font-medium">{t('stats.chart.month')}</th>
					<th scope="col" class="py-1 text-right font-medium">{t('stats.chart.value')}</th>
				</tr>
			</thead>
			<tbody class="divide-y divide-border">
				{#each months as entry (entry.month)}
					<tr>
						<td class="py-1">{monthLong(entry.month, i18n.locale)}</td>
						<td class="py-1 text-right tabular-nums">{format(entry.value)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</details>
</figure>
