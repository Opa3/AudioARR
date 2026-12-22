<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { X } from '@lucide/svelte';
	import { frame, inView, placeCard, type Box, type Size } from './place.ts';
	import SetupLook from './SetupLook.svelte';
	import { samePage } from './steps.ts';
	import { tour } from './tour.svelte.ts';

	/**
	 * Draws the tour that is running (docs/einfuehrung.md): goes to the page of the step, darkens
	 * everything but the part the step is about and shows the text next to it. A step that sets
	 * something up shows its choices in the card. Once in the root layout, for the admin area (the
	 * request app has its introduction and tips instead).
	 */

	/** Other parts than the first of a step count after this long on its page (milliseconds). */
	const FALLBACK_AFTER = 1200;
	/** With no part on the page after this long, the card shows in the middle. */
	const CENTER_AFTER = 1800;
	/** ... also when the page of the step never opened. */
	const ARRIVE_BY = 4000;
	/** Room a part keeps to the top and bottom of the screen, where bars may lie over it. */
	const BARS = 72;

	const step = $derived(tour.step);
	const index = $derived(tour.running?.index ?? 0);
	const total = $derived(tour.running?.steps.length ?? 0);
	const last = $derived(index === total - 1);

	/** The frame around the highlighted part. `null`: nothing to point at. */
	let spot = $state.raw<Box | null>(null);
	/** The side navigation: the card goes next to it instead of over its other entries. */
	let beside = $state(false);
	/** The card shows once it is known where it goes. */
	let ready = $state(false);
	let view = $state.raw<Size>({ width: 0, height: 0 });
	let size = $state.raw<Size>({ width: 0, height: 0 });
	let card = $state<HTMLDivElement | null>(null);
	let primary = $state<HTMLButtonElement | null>(null);

	const placement = $derived(placeCard(spot, size, view, beside));

	function boxOf(element: Element): Box {
		const rect = element.getBoundingClientRect();
		return { top: rect.top, left: rect.left, width: rect.width, height: rect.height };
	}

	/** The first element with one of the names that is shown (not the hidden twin of it). */
	function find(names: readonly string[]): HTMLElement | null {
		for (const name of names) {
			for (const element of document.querySelectorAll<HTMLElement>(`[data-tour~="${name}"]`)) {
				const box = boxOf(element);
				if (box.width > 0 && box.height > 0) return element;
			}
		}
		return null;
	}

	/** Fixed bars and what sticks to the screen cannot be scrolled to, and need not be. */
	function pinned(element: HTMLElement): boolean {
		for (let node: HTMLElement | null = element; node; node = node.parentElement) {
			const position = getComputedStyle(node).position;
			if (position === 'fixed' || position === 'sticky') return true;
		}
		return false;
	}

	/** Scroll so that the part shows and the card has room next to it. */
	function bringIntoView(element: HTMLElement, screen: Size, nextTo: boolean): void {
		if (pinned(element)) return;
		const box = boxOf(element);
		const shows = inView(box, screen, BARS);
		const room = placeCard(frame(box, screen), size, screen, nextTo).side !== 'over';
		if (shows && room) return;
		if (shows || box.height > screen.height - 2 * BARS) {
			// No room for the card, or taller than the screen: put its start below the top bar.
			window.scrollBy({ top: box.top - BARS - 24, behavior: 'instant' });
		} else {
			element.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
		}
	}

	function sameBox(a: Box | null, b: Box | null): boolean {
		if (a === null || b === null) return a === b;
		return a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;
	}

	// One loop per step: go to its page, then keep the frame on the part while the page loads,
	// scrolls or changes size.
	$effect(() => {
		const current = step;
		spot = null;
		ready = false;
		if (!current) return;

		const path = current.route ? resolve(current.route) : null;
		if (current.route && path && !samePage(window.location.pathname, path)) {
			void goto(resolve(current.route));
		}

		const names = current.targets ?? [];
		const began = performance.now();
		let arrived: number | null = null;
		let part: HTMLElement | null = null;
		let request = 0;

		const tick = (): void => {
			request = requestAnimationFrame(tick);
			const now = performance.now();
			const screen = { width: window.innerWidth, height: window.innerHeight };
			if (screen.width !== view.width || screen.height !== view.height) view = screen;
			if (card && (card.offsetWidth !== size.width || card.offsetHeight !== size.height)) {
				size = { width: card.offsetWidth, height: card.offsetHeight };
			}

			const here = path === null || samePage(window.location.pathname, path);
			if (here && arrived === null) arrived = now;
			const waited = arrived === null ? 0 : now - arrived;

			const found = here ? find(waited > FALLBACK_AFTER ? names : names.slice(0, 1)) : null;
			if (found !== part) {
				part = found;
				if (part) {
					const aside = part.closest('aside');
					beside = aside !== null && aside.offsetHeight > aside.offsetWidth;
					bringIntoView(part, screen, beside);
				}
			}

			let next = part ? frame(boxOf(part), screen) : null;
			// Scrolled off the screen: nothing to point at just now.
			if (next && (next.width <= 0 || next.height <= 0)) next = null;
			if (!sameBox(next, spot)) spot = next;

			if (!ready) {
				ready =
					part !== null ||
					(here && names.length === 0) ||
					waited > CENTER_AFTER ||
					now - began > ARRIVE_BY;
			}
		};
		request = requestAnimationFrame(tick);
		return () => cancelAnimationFrame(request);
	});

	// The keyboard goes on with the tour: Enter on "Weiter".
	$effect(() => {
		if (ready && step) primary?.focus({ preventScroll: true });
	});

	function trapFocus(event: KeyboardEvent): void {
		const buttons = [...(card?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])];
		if (buttons.length === 0) return;
		const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
		const to = event.shiftKey
			? at <= 0
				? buttons.length - 1
				: at - 1
			: at === buttons.length - 1
				? 0
				: at + 1;
		event.preventDefault();
		buttons[to].focus();
	}

	// Keys belong to the tour while it shows, before the page gets them: its own shortcuts
	// (swiping, say) must not act on what lies behind the card.
	$effect(() => {
		if (!step) return;

		function onkeydown(event: KeyboardEvent): void {
			const target = event.target instanceof Element ? event.target : null;
			// On the choices of a step the arrow keys do not leave the step by accident.
			const typing =
				target?.closest('input, textarea, select, [contenteditable], [data-tour-form]') != null;
			event.stopPropagation();

			if (event.key === 'Escape') {
				event.preventDefault();
				event.stopPropagation();
				tour.end();
			} else if (event.key === 'ArrowRight' && !typing) {
				event.preventDefault();
				event.stopPropagation();
				tour.next();
			} else if (event.key === 'ArrowLeft' && !typing) {
				event.preventDefault();
				event.stopPropagation();
				tour.back();
			} else if (event.key === 'Tab') {
				trapFocus(event);
			}
		}

		window.addEventListener('keydown', onkeydown, true);
		return () => window.removeEventListener('keydown', onkeydown, true);
	});

	const buttonClass = 'rounded-md px-3 py-1.5 text-sm font-medium';
</script>

{#if step}
	<!-- Clicks stay with the tour. -->
	<div class="blocker"></div>

	{#if spot}
		<div
			class="spot"
			data-tour-spot
			style:top="{spot.top}px"
			style:left="{spot.left}px"
			style:width="{spot.width}px"
			style:height="{spot.height}px"
		></div>
	{:else}
		<div class="shade"></div>
	{/if}

	<div
		bind:this={card}
		role="dialog"
		aria-modal="true"
		aria-labelledby="tour-title"
		aria-describedby="tour-text"
		data-tour-card={step.id}
		data-side={placement.side}
		class="fixed z-[62] grid w-[min(22rem,calc(100vw-1.5rem))] gap-2 rounded-xl border border-border bg-surface-raised p-4 shadow-xl"
		style:top="{placement.top}px"
		style:left="{placement.left}px"
		style:visibility={ready ? 'visible' : 'hidden'}
	>
		<div class="flex items-center justify-between gap-3">
			<p class="text-xs font-medium text-fg-muted">
				{t('tour.progress', { step: index + 1, total })}
			</p>
			<button
				type="button"
				onclick={() => tour.end()}
				aria-label={t('tour.close')}
				title={t('tour.close')}
				class="-m-1 rounded-md p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				<X class="size-4" aria-hidden="true" />
			</button>
		</div>
		<div
			class="h-1 overflow-hidden rounded-full bg-surface-sunken"
			role="presentation"
			aria-hidden="true"
		>
			<div class="h-full bg-accent" style:width="{((index + 1) / total) * 100}%"></div>
		</div>
		<h2 id="tour-title" class="mt-1 text-base font-semibold">{t(step.title)}</h2>
		<p id="tour-text" class="text-sm">{t(step.text)}</p>
		{#if step.form}
			<div class="mt-2" data-tour-form={step.form}>
				<SetupLook />
			</div>
		{/if}
		<div class="mt-2 flex flex-wrap items-center gap-2">
			{#if !last}
				<button
					type="button"
					onclick={() => tour.end()}
					class={[buttonClass, '-ml-3 text-fg-muted hover:text-fg']}
				>
					{t('tour.skip')}
				</button>
			{/if}
			<span class="flex-1"></span>
			{#if index > 0}
				<button
					type="button"
					onclick={() => tour.back()}
					class={[buttonClass, 'border border-border hover:bg-surface-sunken']}
				>
					{t('tour.back')}
				</button>
			{/if}
			<button
				bind:this={primary}
				type="button"
				onclick={() => tour.next()}
				class={[buttonClass, 'bg-accent text-accent-fg']}
			>
				{t(last ? 'tour.finish' : index === 0 ? 'tour.start' : 'tour.next')}
			</button>
		</div>
	</div>
{/if}

<style>
	/* The same in the light and the dark design: the page steps back, the part stays lit. */
	.blocker {
		position: fixed;
		inset: 0;
		z-index: 60;
	}

	.shade,
	.spot {
		position: fixed;
		z-index: 61;
		pointer-events: none;
	}

	.shade {
		inset: 0;
		background: rgb(0 0 0 / 0.55);
	}

	.spot {
		border-radius: 0.75rem;
		outline: 2px solid var(--accent);
		box-shadow: 0 0 0 200vmax rgb(0 0 0 / 0.55);
	}
</style>
