<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { animationOf, MOTION, reducedMotion } from '#lib/motion.ts';
	import { onDestroy, untrack } from 'svelte';
	import type { Attachment } from 'svelte/attachments';
	import { grownRails, type Journey, type JourneyStep } from './journey.ts';

	/**
	 * The four steps on a book (portal prototype, "Journey"): "So geht es weiter" before a
	 * request, "So weit ist es" after it. Numbered circles joined by a rail: done steps filled in
	 * paper, the current one with a ring and `aria-current="step"` (`journey.current`), amber where
	 * it waits for the person; a step the request still stands at below a question keeps its ring.
	 * Stacked on phones; `wide` (the page of a book) in four columns from 900px.
	 *
	 * After "Anfragen" here (`grow` went up) the heading changes at once, the steps hold a moment
	 * (`MOTION.rail.delay`), then the rail to the next step grows in paper (`MOTION.rail`, down on
	 * phones, to the right from 900px) while the circles change colour (`MOTION.step`), as in the
	 * prototype. A change that came by itself (a live update) and reduced motion change them at
	 * once.
	 */
	let {
		journey,
		heading = 'h3',
		wide = false,
		grow = 0
	}: {
		journey: Journey;
		/** The level below the book's title: h3 in the sheet, h2 on the page. */
		heading?: 'h2' | 'h3';
		wide?: boolean;
		/** Goes up when the person's tap made the request: the next change of the steps grows. */
		grow?: number;
	} = $props();

	const id = $props.id();

	/** The steps of before, while they hold after the tap. */
	let held = $state<Journey | null>(null);
	/** The circles change colour while the steps move after a tap, never by themselves. */
	let moving = $state(false);
	const drawn = $derived(held ?? journey);
	/** The rails to grow once the held steps give way, by the index of their step. */
	let growing: number[] = [];
	let timers: ReturnType<typeof setTimeout>[] = [];
	let seen: Journey | null = null;
	let seenGrow: number | null = null;
	let armed = false;

	function clearTimers(): void {
		for (const timer of timers) clearTimeout(timer);
		timers = [];
	}
	onDestroy(clearTimers);

	$effect.pre(() => {
		const now = journey;
		const bump = grow;
		untrack(() => {
			if (seenGrow !== null && bump !== seenGrow) armed = true;
			seenGrow = bump;
			const before = seen;
			if (now === before) return;
			seen = now;
			if (!armed || before === null) return;
			armed = false;
			const rails = grownRails(held ?? before, now);
			if (rails.length === 0 || reducedMotion()) return;
			clearTimers();
			held ??= before;
			moving = true;
			timers.push(
				setTimeout(() => {
					growing = rails;
					held = null;
				}, MOTION.rail.delay),
				setTimeout(() => (moving = false), MOTION.rail.delay + MOTION.rail.ms)
			);
		});
	});

	/** The paper of a rail that just became done grows from its step to the next. */
	function grows(index: number): Attachment<HTMLElement> {
		return (fill) => {
			if (!growing.includes(index) || typeof fill.animate !== 'function') return;
			growing = growing.filter((rail) => rail !== index);
			const rail = fill.parentElement;
			const across = rail !== null && rail.offsetWidth > rail.offsetHeight;
			const axis = across ? 'scaleX' : 'scaleY';
			const { duration, easing } = animationOf('rail');
			fill.animate([{ transform: `${axis}(0)` }, { transform: `${axis}(1)` }], {
				duration,
				easing
			});
		};
	}

	/** Todo: a quiet ring; done: filled in paper; now: a strong ring, amber when it needs you. */
	function circle(step: JourneyStep): string {
		if (step.state === 'done') return 'border-[1.5px] border-accent bg-accent text-accent-fg';
		if (step.state === 'now') {
			return step.needs
				? 'border-2 border-warn bg-surface text-warn'
				: 'border-2 border-accent bg-surface text-accent';
		}
		return 'border-[1.5px] border-border bg-surface text-fg-muted';
	}
</script>

<section aria-labelledby={`${id}-title`} class={['pt-6 pb-2', wide && 'desktop:pt-9 desktop:pb-0']}>
	<svelte:element
		this={heading}
		id={`${id}-title`}
		class={['mb-3.5 title-section', wide && 'desktop:mb-4.5']}
	>
		{t(journey.heading)}
	</svelte:element>
	<ol class={['grid', wide && 'desktop:grid-cols-4']}>
		{#each drawn.steps as step, index (step.title)}
			<li
				aria-current={index === drawn.current ? 'step' : undefined}
				class={[
					'relative grid grid-cols-[1.875rem_minmax(0,1fr)] content-start gap-3.5 pb-4.5 last:pb-0',
					wide && 'desktop:grid-cols-none desktop:gap-3 desktop:pr-4.5 desktop:pb-0'
				]}
			>
				<span
					aria-hidden="true"
					class={[
						'relative z-1 grid size-7.5 place-items-center rounded-full text-sm leading-none font-semibold',
						moving &&
							'transition-[background-color,color,border-color] duration-(--motion-step) ease-(--motion-ease-standard)',
						circle(step)
					]}
				>
					{index + 1}
				</span>
				{#if index < drawn.steps.length - 1}
					<!-- The rail to the next step: paper once this one is done. -->
					<span
						aria-hidden="true"
						class={[
							'absolute top-7.5 bottom-0 left-3.5 w-0.5 bg-border',
							wide &&
								'desktop:top-3.5 desktop:right-0 desktop:bottom-auto desktop:left-7.5 desktop:h-0.5 desktop:w-auto'
						]}
					>
						{#if step.state === 'done'}
							<span
								{@attach grows(index)}
								class={['absolute inset-0 origin-top bg-accent', wide && 'desktop:origin-left']}
							></span>
						{/if}
					</span>
				{/if}
				<div class="min-w-0">
					<b
						class={[
							'block text-lg leading-[1.3] font-semibold text-balance',
							step.state === 'todo' ? 'text-fg-muted' : 'text-fg'
						]}
					>
						{t(step.title)}
						{#if step.suffix}<span class="sr-only">({t(step.suffix)})</span>{/if}
					</b>
					<p
						class={[
							'mt-0.5 text-sm text-pretty',
							step.state === 'now' ? 'text-fg-muted' : 'text-fg-faint',
							wide && 'desktop:max-w-[26ch]'
						]}
					>
						{t(step.text)}
					</p>
				</div>
			</li>
		{/each}
	</ol>
</section>
