<script lang="ts">
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import { requestHref } from '#lib/app/requests.ts';
	import type { JourneyStepState, WayLine } from '#lib/book/journey.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio } from '@lucide/svelte';

	/**
	 * One request in "Unterwegs" (prototype-spec §8): the cover, the title, the four parts of the
	 * way as a bar, and "Schritt {n} von 4: {Text}" from the same steps as its book. The whole row
	 * opens the book (a whole series: its request's page); withdrawing stays on the book.
	 */
	let { wish, line }: { wish: Wish; line: WayLine } = $props();

	let failed = $state(false);

	const cover = $derived(
		wish.book?.cover_url ??
			wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url ??
			null
	);

	/** Done parts in paper, the current one at 45 %, the rest in the colour of the lines. */
	const PART: Record<JourneyStepState, string> = {
		done: 'bg-fg',
		now: 'bg-fg/45',
		todo: 'bg-border'
	};
</script>

<a
	href={requestHref(wish)}
	class="group/way grid grid-cols-[3.5rem_minmax(0,1fr)] items-center gap-3 py-3 text-left hover:bg-surface-raised"
>
	<span
		class="block size-14 overflow-hidden rounded-cover bg-surface-sunken outline-offset-2 outline-fg group-hover/way:outline-2"
	>
		{#if cover && !failed}
			<img
				src={cover}
				alt=""
				loading="lazy"
				referrerpolicy="no-referrer"
				onerror={() => (failed = true)}
				class="size-full object-cover"
			/>
		{:else}
			<span class="grid size-full place-items-center text-fg-faint" aria-hidden="true">
				<BookAudio class="size-6" />
			</span>
		{/if}
	</span>
	<span class="min-w-0">
		<span class="block font-semibold wrap-break-word hyphens-auto">
			{#if wish.series}<span class="text-fg-muted">{t('wish.seriesPrefix')}</span>{/if}
			{wishTitle(wish)}
		</span>
		<span class="mt-2 grid grid-cols-4 gap-1" aria-hidden="true">
			{#each line.parts as part, index (index)}
				<span class={['h-1 rounded-[2px]', PART[part]]}></span>
			{/each}
		</span>
		<span class="mt-1.5 block text-[0.8125rem] text-fg-muted">
			{t('portal.mine.step', { n: line.step, text: t(line.text, line.params) })}
		</span>
	</span>
</a>
