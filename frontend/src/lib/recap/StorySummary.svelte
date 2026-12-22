<script lang="ts">
	import { BookAudio } from '@lucide/svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import type { SummaryRow } from './summary.ts';

	/**
	 * The last card of the story (prototype-spec §10.4): "Das war alles seit Freitag." and one row
	 * per group of cards (`summaryRows`), each with up to three small covers laid over each other,
	 * its line and the line under it. On the raised surface, light in the light theme. The heading
	 * takes the focus after a step of the person, as the title of every card; "Zu meinen
	 * Hörbüchern" stands at the foot of the card with the other cards' buttons.
	 */
	let { rows, title }: { rows: SummaryRow[]; title: string } = $props();

	/** A cover is 34px wide, and each one more lies 12px over the one before. */
	const COVER = 34;
	const STEP = 22;

	/** The covers take the same width in every row, so that the lines start in one column. */
	const width = $derived(
		COVER + STEP * Math.max(0, Math.max(1, ...rows.map((row) => row.covers.length)) - 1)
	);

	/** Covers that could not be loaded: the book symbol instead. */
	const failed = new SvelteSet<string>();
</script>

<div class="grid">
	<h2 tabindex="-1" class="title-story outline-none">{title}</h2>
	{#if rows.length > 0}
		<ul role="list" class="mt-4.5 grid gap-3">
			{#each rows as row (row.kind + row.line)}
				<li class="flex items-center gap-3">
					<span class="flex shrink-0" style:width={`${width}px`} aria-hidden="true">
						{#each row.covers as cover, index (index)}
							{@const id = `${row.kind}:${row.line}:${index}`}
							<span
								class={[
									'grid size-8.5 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-surface-sunken text-fg-faint outline-2 outline-surface-raised',
									index > 0 && '-ml-3'
								]}
							>
								{#if cover && !failed.has(id)}
									<img
										src={cover}
										alt=""
										referrerpolicy="no-referrer"
										onerror={() => failed.add(id)}
										class="size-full object-cover"
									/>
								{:else}
									<BookAudio class="size-4" />
								{/if}
							</span>
						{/each}
					</span>
					<span class="min-w-0 flex-1 text-base leading-tight font-semibold">
						{row.line}
						{#if row.sub}
							<small class="mt-0.5 block text-[0.8125rem] font-normal text-fg-muted">
								{row.sub}
							</small>
						{/if}
					</span>
				</li>
			{/each}
		</ul>
	{/if}
</div>
