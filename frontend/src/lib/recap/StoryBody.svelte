<script lang="ts">
	import type { JourneyStepState } from '#lib/book/journey.ts';
	import { dotClass } from '#lib/portal/state.ts';
	import { BookAudio } from '@lucide/svelte';
	import type { StoryCard } from './cards.ts';

	/**
	 * What a card of the story says (prototype-spec §10.2): the cover, the state word with its
	 * dot, the title in Newsreader (`tabindex="-1"`, where the focus goes after a step of the
	 * person), the text with its bold lead ("Danke!", "Angefragt."), and the four parts of the way
	 * where the card has them. Vertically centred in the room the head and the buttons leave (the
	 * story lets it rise into place).
	 */
	let { card }: { card: StoryCard } = $props();

	/** Covers that could not be loaded: the book symbol instead. */
	let failed = $state<string | null>(null);

	/** Done parts in white, the current one at half, the rest at a quarter (prototype). */
	const PART: Record<JourneyStepState, string> = {
		done: 'bg-scrim-fg',
		now: 'bg-scrim-fg/50',
		todo: 'bg-scrim-fg/25'
	};
</script>

<div class="grid justify-items-start">
	<div
		class="mb-6.5 aspect-square w-[min(62vw,250px,30vh)] overflow-hidden rounded-panel bg-scrim-ink/30 outline outline-scrim-fg/14 desktop:w-[min(230px,30vh)]"
		aria-hidden="true"
	>
		{#if card.cover && failed !== card.key}
			<img
				src={card.cover}
				alt=""
				referrerpolicy="no-referrer"
				onerror={() => (failed = card.key)}
				class="size-full object-cover"
			/>
		{:else}
			<span class="grid size-full place-items-center text-scrim-fg/60">
				<BookAudio class="size-1/3" />
			</span>
		{/if}
	</div>
	<p class="mt-1 inline-flex max-w-full items-center gap-1.5 text-sm font-semibold text-scrim-fg">
		<span class={['size-1.75 shrink-0 rounded-full', dotClass[card.dot]]} aria-hidden="true"></span>
		<span class="min-w-0">{card.word}</span>
	</p>
	<h2 tabindex="-1" class="mt-2 max-w-full title-story outline-none">{card.title}</h2>
	{#if card.text.text || card.text.lead}
		<p class="mt-2.5 max-w-[34ch] text-base text-scrim-fg/90">
			{#if card.text.lead}<b class="font-bold text-scrim-fg">{card.text.lead}</b>{/if}
			{card.text.text}
		</p>
	{/if}
	{#if card.bar}
		<span class="mt-4 grid w-full max-w-[260px] grid-cols-4 gap-1" aria-hidden="true">
			{#each card.bar as part, index (index)}
				<i class={['h-1.25 rounded-[2px]', PART[part]]}></i>
			{/each}
		</span>
	{/if}
</div>
