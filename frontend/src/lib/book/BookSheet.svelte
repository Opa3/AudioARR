<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { animationOf, transitionOf } from '#lib/motion.ts';
	import { X } from '@lucide/svelte';
	import { onMount, untrack } from 'svelte';
	import type { Attachment } from 'svelte/attachments';
	import type { TransitionConfig } from 'svelte/transition';
	import BookView from './BookView.svelte';
	import { cancelCoverFlight } from './fly.ts';
	import { fromTextField } from './open.svelte.ts';
	import { endSwipe, moveSwipe, startSwipe, takeSwipe, type Swipe } from './swipe.ts';

	/**
	 * The book as a sheet over the view, on phones (portal prototype "Buch als Bühne"): it slides
	 * up from the bottom, 28px of the dimmed view stay visible above it, and it scrolls by itself
	 * while the view under it stands still. The X stays at the top while it scrolls; the scrim,
	 * the X, "Schließen" at its end and Esc close it (`onclose`). From 600px at most 600px wide.
	 *
	 * A dialog without `showModal()`: everything outside a modal dialog is inert, the toast too,
	 * so the frame that hosts the sheet makes the view under it inert instead and keeps the toast
	 * beside it in reach (docs/oberflaeche.md). Both carry `data-book-layer` for the click guard.
	 *
	 * Dragged down from its top it follows the finger, and let go it closes as the X does or
	 * springs back (`swipe.ts`).
	 */
	let { asin, onclose }: { asin: string; onclose: () => void } = $props();

	let sheet = $state<HTMLElement | null>(null);
	const titleId = $props.id();

	/** Where the finger left the sheet when a swipe closed it, in pixels down. */
	let dragged = $state(0);
	/** The sheet goes down (closing): no finger takes it any more. */
	let leaving = false;

	/**
	 * Up from below the screen, and down again when it closes (`MOTION.sheetIn`, `sheetOut`), from
	 * where the finger left it after a swipe (`from`, pixels). Going down it stops the cover still
	 * flying into it (`cancelCoverFlight` at the start of the slide): the book in it stays until
	 * the sheet is gone, the cover must not land there.
	 */
	function slide(
		_node: Element,
		{ motion, from = 0 }: { motion: 'sheetIn' | 'sheetOut'; from?: number }
	): TransitionConfig {
		return {
			...transitionOf(motion),
			css: (progress) =>
				from === 0
					? `transform: translateY(${(1 - progress) * 105}%);`
					: `transform: translateY(calc(${from}px + ${1 - progress} * (105% - ${from}px)));`
		};
	}

	/**
	 * The swipe down (phones, prototype-spec §5.7): from the top of the sheet's scroll with one
	 * finger the sheet follows the finger; let go, it closes as the X does (`onclose`: back in the
	 * history, the focus back, the shield) or springs back (`MOTION.swipeBack`). A finger going down
	 * while the sheet still comes up or springs back takes it where it stands: the motion ends
	 * there, and the sheet follows the finger. A second finger ends the swipe, and the sheet goes
	 * back. Under reduced motion it still follows the finger, and is back at once.
	 */
	const swipeable: Attachment<HTMLElement> = (node) => {
		let swipe: Swipe | null = null;
		const place = (dy: number): void => {
			node.style.transform = dy === 0 ? '' : `translateY(${dy}px)`;
		};
		/** Back to its place from `dy` pixels down. */
		const back = (dy: number): void => {
			place(0);
			if (dy > 0) {
				node.animate(
					[{ transform: `translateY(${dy}px)` }, { transform: 'none' }],
					animationOf('swipeBack')
				);
			}
		};
		/** Where the sheet stands while it moves by itself, in pixels down. */
		const standing = (): number => {
			const transform = getComputedStyle(node).transform;
			return !transform || transform === 'none' ? 0 : new DOMMatrixReadOnly(transform).m42;
		};
		const start = (event: TouchEvent): void => {
			if (leaving) {
				swipe = null;
				return;
			}
			if (swipe !== null && event.touches.length > 1) {
				// A second finger ends the swipe: the sheet goes back to its place.
				const dy = swipe.dy;
				swipe = null;
				back(dy);
				return;
			}
			const first = event.touches[0];
			swipe = first
				? startSwipe({
						touches: event.touches.length,
						y: first.clientY,
						scrollTop: node.scrollTop,
						at: performance.now()
					})
				: null;
		};
		const move = (event: TouchEvent): void => {
			const first = event.touches[0];
			if (!swipe || !first || leaving) return;
			let current = swipe;
			const moving = node.getAnimations();
			if (current.dy === 0 && first.clientY > current.y && moving.length > 0) {
				// It still comes up or springs back: the finger takes it where it stands.
				const from = standing();
				for (const animation of moving) animation.finish();
				current = takeSwipe(current, { y: first.clientY, from });
			}
			const next = moveSwipe(current, { touches: event.touches.length, y: first.clientY });
			if (next === null) {
				swipe = null;
				back(current.dy);
				return;
			}
			// The sheet moves, not its content and not the view under it.
			event.preventDefault();
			swipe = next;
			place(next.dy);
		};
		const end = (): void => {
			const done = swipe;
			swipe = null;
			if (!done || leaving) return;
			const ending = endSwipe(done, performance.now());
			if (ending === 'close') {
				dragged = done.dy;
				onclose();
			} else if (ending === 'back') {
				back(done.dy);
			}
		};
		node.addEventListener('touchstart', start, { passive: true });
		node.addEventListener('touchmove', move, { passive: false });
		node.addEventListener('touchend', end);
		node.addEventListener('touchcancel', end);
		return () => {
			node.removeEventListener('touchstart', start);
			node.removeEventListener('touchmove', move);
			node.removeEventListener('touchend', end);
			node.removeEventListener('touchcancel', end);
		};
	};

	/** The scrim (`MOTION.scrimIn`, `scrimOut`). */
	function fade(_node: Element, motion: 'scrimIn' | 'scrimOut'): TransitionConfig {
		return { ...transitionOf(motion), css: (progress) => `opacity: ${progress};` };
	}

	// Another book in the same sheet (a similar title, another reading) starts at its top.
	$effect(() => {
		void asin;
		untrack(() => sheet?.scrollTo({ top: 0 }));
	});

	onMount(() => {
		// The view under the sheet does not scroll along.
		const root = document.documentElement;
		const before = root.style.overflow;
		root.style.overflow = 'hidden';
		// The focus is in the sheet at once; the book moves it to its title once that is there.
		sheet?.focus({ preventScroll: true });
		return () => {
			root.style.overflow = before;
		};
	});

	/**
	 * Esc closes the sheet, unless a dialog of the book is open over it and takes Esc itself, or
	 * it was meant for a field (the note to the admin is not lost by it).
	 */
	function keydown(event: KeyboardEvent): void {
		if (event.key !== 'Escape' || event.defaultPrevented) return;
		if (document.querySelector('dialog[open]') || fromTextField(event.target)) return;
		event.preventDefault();
		onclose();
	}
</script>

<svelte:window onkeydown={keydown} />

<div
	aria-hidden="true"
	data-book-layer
	onclick={onclose}
	in:fade={'scrimIn'}
	out:fade={'scrimOut'}
	class="fixed inset-0 z-30 bg-scrim"
></div>
<div
	bind:this={sheet}
	role="dialog"
	aria-modal="true"
	aria-labelledby={titleId}
	tabindex="-1"
	data-book-layer
	{@attach swipeable}
	in:slide={{ motion: 'sheetIn' }}
	out:slide={{ motion: 'sheetOut', from: dragged }}
	onoutrostart={() => {
		leaving = true;
		cancelCoverFlight();
	}}
	class="fixed inset-x-0 top-7 bottom-0 z-30 mx-auto w-full max-w-[37.5rem] [scrollbar-width:none] overflow-y-auto overscroll-contain rounded-t-sheet bg-surface outline-none [&::-webkit-scrollbar]:hidden"
>
	<!-- Sticky at the top while the sheet scrolls, over the stage. -->
	<button
		type="button"
		onclick={onclose}
		aria-label={t('portal.book.close')}
		class="sticky top-2.5 z-3 mt-2.5 mr-3 -mb-13.5 ml-auto grid size-11 place-items-center rounded-full text-scrim-fg"
	>
		<span class="grid size-8 place-items-center rounded-full bg-scrim-ink/60">
			<X class="size-4.5" strokeWidth={2.4} aria-hidden="true" />
		</span>
	</button>
	<BookView {asin} shell="sheet" {onclose} {titleId} />
</div>
