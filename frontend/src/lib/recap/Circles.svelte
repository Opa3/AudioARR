<script lang="ts">
	import { viewHeading } from '#lib/book/open.svelte.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { visitDay } from './day.ts';
	import { openStory } from './open.svelte.ts';
	import { cardFor, circleSeen, recap } from './recap.svelte.ts';

	/*
	 * "Seit deinem letzten Besuch" on Entdecken (prototype-spec §4.3): one round cover per item, in
	 * the server's order, with what happened in a word under it ("Bereit zum Hören", "Frage an
	 * dich", ...). A tap opens the story at that item. A circle whose card the story showed turns
	 * grey. Nothing at all without items.
	 */
	const id = $props.id();

	const current = $derived(recap.current);
	const circles = $derived(
		recap.items.map((item) => ({
			card: cardFor(item, recap.loadedAt),
			seen: circleSeen(item)
		}))
	);
	const day = $derived(
		current ? visitDay(current.since, recap.loadedAt, { locale: i18n.locale, translate: t }) : ''
	);

	/** Covers that could not be loaded: the book symbol instead. */
	const failed = new SvelteSet<string>();

	let list = $state<HTMLElement | null>(null);
	/** The keys of the circles as they stand, in their order. */
	let standing: string[] = [];

	// A load took the circle with the focus away: the focus goes to the circle now in its place,
	// else to the view's heading, rather than to the start of the page.
	$effect.pre(() => {
		const keys = circles.map(({ card }) => card.key);
		untrack(() => {
			const active = document.activeElement;
			const key =
				active instanceof HTMLElement && list?.contains(active)
					? active.dataset.recapKey
					: undefined;
			const place = key === undefined || keys.includes(key) ? -1 : standing.indexOf(key);
			standing = keys;
			if (place < 0) return;
			void tick().then(() => {
				const now = document.activeElement;
				if (now !== null && now !== document.body) return;
				const buttons = list?.querySelectorAll<HTMLElement>('[data-recap-key]') ?? [];
				const target = buttons[Math.min(place, buttons.length - 1)] ?? viewHeading();
				target?.focus({ preventScroll: true });
			});
		});
	});
</script>

{#if circles.length > 0}
	<!-- `min-w-0`: in the grid of Entdecken a long row must not widen the page, it scrolls. -->
	<section aria-labelledby={`${id}-title`} class="min-w-0">
		<header class="mb-2.5 flex items-baseline justify-between gap-3">
			<h2 id={`${id}-title`} class="text-base leading-tight font-bold">{t('recap.title')}</h2>
			{#if day}<span class="shrink-0 text-sm text-fg-muted">{day}</span>{/if}
		</header>
		<!--
			Phones: one row to the edges of the screen that scrolls sideways; a mouse below 900px
			wraps it instead. The padding leaves room for the frame of a circle under the mouse.
		-->
		<ul
			bind:this={list}
			class="-mx-4 -my-1.5 flex scroll-px-4 [scrollbar-width:none] gap-2.5 overflow-x-auto px-4 py-1.5 desktop:-mx-1.5 desktop:scroll-px-1.5 desktop:gap-3 desktop:px-1.5 wide:gap-4.5 pointer-fine:max-desktop:flex-wrap pointer-fine:max-desktop:gap-y-3 pointer-fine:max-desktop:overflow-x-visible [&::-webkit-scrollbar]:hidden"
		>
			{#each circles as { card, seen } (card.key)}
				<li class="shrink-0">
					<button
						type="button"
						data-recap-key={card.key}
						aria-label={t(seen ? 'recap.circleSeen' : 'recap.circle', {
							title: card.title,
							caption: card.caption
						})}
						onclick={(event) => void openStory(card.key, event.currentTarget)}
						class="group/circle grid w-20 justify-items-center gap-1.5 text-center desktop:w-21 wide:w-23"
					>
						<span
							class={[
								// As the prototype's ring: 68 px inside the 3 px gap and the 2.5 px ring.
								'box-content block size-17 rounded-full border-[2.5px] p-0.75 transition-colors duration-(--motion-circle-seen) ease-(--motion-ease-standard) group-hover/circle:outline-2 group-hover/circle:outline-offset-2 group-hover/circle:outline-fg desktop:size-18 wide:size-20',
								seen ? 'border-border' : 'border-fg'
							]}
						>
							<span class="block size-full overflow-hidden rounded-full bg-surface-sunken">
								{#if card.cover && !failed.has(card.key)}
									<img
										src={card.cover}
										alt=""
										loading="lazy"
										referrerpolicy="no-referrer"
										onerror={() => failed.add(card.key)}
										class="size-full object-cover"
									/>
								{:else}
									<span class="grid size-full place-items-center text-fg-faint">
										<BookAudio class="size-1/3" aria-hidden="true" />
									</span>
								{/if}
							</span>
						</span>
						<span
							class={[
								'line-clamp-2 text-xs leading-[1.2] font-semibold transition-colors duration-(--motion-circle-seen) ease-(--motion-ease-standard)',
								seen ? 'text-fg-muted' : 'text-fg'
							]}
						>
							{card.caption}
						</span>
					</button>
				</li>
			{/each}
		</ul>
	</section>
{/if}
