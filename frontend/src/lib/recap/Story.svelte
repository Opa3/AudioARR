<script lang="ts">
	import { sentenceText } from '#lib/book/actions.ts';
	import { pulseTab } from '#lib/book/fly.ts';
	import { desktop, fromTextField } from '#lib/book/open.svelte.ts';
	import { outcomeSentence, type RequestResult } from '#lib/book/requesting.svelte.ts';
	import { SHIELD_MS } from '#lib/book/shield.ts';
	import { coverTint } from '#lib/discover/tint.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { answer, answering, reopen } from '#lib/mine/answering.svelte.ts';
	import { transitionOf } from '#lib/motion.ts';
	import { announce } from '#lib/portal/toast.svelte.ts';
	import { ChevronLeft, ChevronRight, Pause, Play, X } from '@lucide/svelte';
	import { onMount, tick, untrack } from 'svelte';
	import { prefersReducedMotion } from 'svelte/motion';
	import { MediaQuery } from 'svelte/reactivity';
	import type { TransitionConfig } from 'svelte/transition';
	import { cardTiming, type CardAction, type StoryCard } from './cards.ts';
	import { summaryTitle, visitDay } from './day.ts';
	import {
		cardFor,
		cardShown,
		dismissOffer,
		leftToMine,
		noteQuestion,
		recap,
		requestOffer,
		settleOffers,
		summaryReached,
		undoOffer
	} from './recap.svelte.ts';
	import StoryActions, { lightButton } from './StoryActions.svelte';
	import StoryBody from './StoryBody.svelte';
	import StorySummary from './StorySummary.svelte';
	import { summaryRows } from './summary.ts';
	import {
		act,
		acceptsTaps,
		fill,
		hintOf,
		hold,
		HOLD_MS,
		inputKind,
		OVERFLOW_PX,
		overflowed,
		paused,
		pauseShown,
		retell,
		running,
		startClock,
		step,
		storyKey,
		tick as clockTick,
		togglePause,
		waitOf,
		zoneStep,
		type Arrival,
		type CardTiming,
		type Hold,
		type StoryClock
	} from './timing.ts';

	/**
	 * The story "Seit deinem letzten Besuch" over Entdecken (prototype-spec §10.2-§10.6): one card
	 * per item of the recap, in the colour of its cover, and the summary at the end. Its time runs
	 * in the segments at the top and the next card comes by itself, except where a card waits for
	 * the person (`timing.ts`). Taps on the right go forward, on the left back; the arrows, Enter,
	 * Space and K do the same with the keyboard, Esc closes. The summary at the end says what came
	 * in groups (`StorySummary`); "Zu meinen Hörbüchern" on it leaves for "Meine Hörbücher"
	 * (`ontomine`, with whether the focus was in the story).
	 *
	 * A dialog without `showModal()`, as the book's sheet: the frame that hosts it (`onclose`, the
	 * history entry `page.state.story`) makes the rest inert and keeps the toast in reach. It
	 * shows the recap as it was when it opened; loads wait meanwhile (`holdRecap`), while the
	 * cards follow what this tab does (an answer, a request).
	 *
	 * Seen (`recap.svelte.ts`): every card shown counts; the summary shown after every card moves
	 * the cursor on the server, and so does "Zu meinen Hörbüchern".
	 */
	let {
		at,
		onclose,
		ontomine
	}: { at: string; onclose: () => void; ontomine: (focusHeading: boolean) => void } = $props();

	const now = (): number => performance.now();

	// The recap as it was when the story opened (its circles), and the circle it opened at.
	const shown = untrack(() => ({
		items: recap.items,
		since: recap.current?.since ?? '',
		loadedAt: recap.loadedAt,
		start: Math.max(
			0,
			recap.items.findIndex((item) => item.key === at)
		)
	}));
	const items = shown.items;
	const cards = $derived(items.map((item) => cardFor(item, shown.loadedAt)));
	/** The cards and the summary. */
	const count = items.length + 1;

	function timingAt(index: number): CardTiming {
		return cardTiming(index < items.length ? cards[index] : null);
	}

	const openedAt = now();
	let clock = $state.raw<StoryClock>(
		startClock({
			count,
			index: shown.start,
			card: untrack(() => timingAt(shown.start)),
			reduced: prefersReducedMotion.current,
			now: openedAt
		})
	);
	/** The time of the last frame, for the segment that fills. */
	let frame = $state(openedAt);

	const current = $derived<StoryCard | null>(
		clock.index < items.length ? cards[clock.index] : null
	);
	const summary = $derived(current === null);
	/** The rows of the summary as the cards are now: an answer counts, an offer declined goes. */
	const rows = $derived(
		summaryRows(
			cards.filter((shownCard) => !recap.dismissed.has(shownCard.key)),
			{ locale: i18n.locale, translate: t }
		)
	);

	const fine = new MediaQuery('(hover: hover) and (pointer: fine)');
	const hintKey = $derived(hintOf(clock, inputKind({ fine: fine.current, wide: desktop.current })));
	const day = $derived(
		visitDay(shown.since, shown.loadedAt, { locale: i18n.locale, translate: t })
	);

	let root = $state<HTMLElement | null>(null);
	let card = $state<HTMLElement | null>(null);
	let alive = true;

	// The time runs from frame to frame while it may; the next card comes by itself.
	$effect(() => {
		if (!running(clock)) return;
		let id = requestAnimationFrame(function next() {
			const at = now();
			frame = at;
			const after = clockTick(clock, at, timingAt);
			if (after !== clock) clock = after;
			else id = requestAnimationFrame(next);
		});
		return () => cancelAnimationFrame(id);
	});

	// An answer or a request changed what the card shown asks: it waits, or stops waiting.
	$effect(() => {
		const timing = cardTiming(current);
		untrack(() => (clock = retell(clock, timing, now())));
	});

	// Forward past the summary: the story is over.
	$effect(() => {
		if (clock.closed) untrack(onclose);
	});

	/** How the focus follows the next showing: the title after a step of the person. */
	let focusTitle = false;
	let lastShowing = -1;

	// Another card came into view: it is seen, its offer's "Rückgängig" is gone from the one
	// before, it is measured, and the focus follows it.
	$effect(() => {
		const showing = clock.shownAt;
		const index = clock.index;
		const arrival = clock.arrival;
		untrack(() => {
			if (showing === lastShowing) return;
			lastShowing = showing;
			if (arrival !== 'open') settleOffers();
			problem = null;
			if (index < items.length) cardShown(items[index]);
			// The summary: the cursor moves once every card was seen.
			else void summaryReached();
			const toTitle = focusTitle;
			focusTitle = false;
			void tick().then(() => {
				if (!alive || clock.shownAt !== showing) return;
				card?.scrollTo({ top: 0 });
				measure();
				const active = document.activeElement;
				const lost = active === null || active === document.body;
				if (arrival === 'user' && toTitle) {
					card?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
				} else if (arrival === 'auto' && lost) {
					card?.focus({ preventScroll: true });
				}
			});
		});
	});

	/** The content of a card that is taller than the card waits, with a hint (not the summary). */
	function measure(): void {
		if (!card) return;
		const over = !summary && card.scrollHeight > card.clientHeight + OVERFLOW_PX;
		clock = overflowed(clock, over, now());
	}

	// The colours of the covers, asked for once at the start; the colour changes between two
	// cards in 420ms, but not on opening, where the first card's colour stands at once.
	let tints = $state<Record<string, string>>({});
	let swapping = $state(false);

	onMount(() => {
		const root = document.documentElement;
		const before = root.style.overflow;
		// The view under the story does not scroll along.
		root.style.overflow = 'hidden';
		card?.focus({ preventScroll: true });
		for (const shownCard of untrack(() => cards)) {
			void coverTint(shownCard.cover).then((tint) => {
				if (tint && alive) tints[shownCard.key] = tint;
			});
		}
		const first = untrack(() => cards[shown.start]?.cover ?? null);
		let frameId = 0;
		const late = setTimeout(arm, 400);
		void coverTint(first).then(arm);
		function arm(): void {
			clearTimeout(late);
			if (frameId !== 0 || !alive) return;
			frameId = requestAnimationFrame(() => {
				frameId = requestAnimationFrame(() => (swapping = true));
			});
		}
		const observer = new ResizeObserver(() => measure());
		if (card) observer.observe(card);
		return () => {
			alive = false;
			clearTimeout(late);
			cancelAnimationFrame(frameId);
			clearTimeout(holdTimer);
			observer.disconnect();
			root.style.overflow = before;
		};
	});

	/**
	 * What the card says rises into place (prototype-spec §10.6): when the story opens, after a
	 * step of the person and when the person's act changed its words. A card that came by itself
	 * stands still.
	 */
	function rise(_node: Element, { arrival }: { arrival: Arrival }): TransitionConfig {
		if (arrival === 'auto') return { duration: 0 };
		return {
			...transitionOf('storyRise'),
			css: (progress) =>
				`opacity: ${progress}; transform: translateY(${(1 - progress) * 12}px) scale(${0.97 + 0.03 * progress});`
		};
	}

	/** The words of the card shown changed after the person acted on it: they rise in again. */
	let retold = $state({ showing: -1, count: 0 });
	function riseAgain(): void {
		retold = { showing: clock.shownAt, count: retold.count + 1 };
	}
	const arrival = $derived<Arrival>(retold.showing === clock.shownAt ? 'user' : clock.arrival);

	/** The card scales in when the story opens. */
	function open(node: Element): TransitionConfig {
		void node;
		return {
			...transitionOf('storyOpen'),
			css: (progress) => `opacity: ${progress}; transform: scale(${0.96 + 0.04 * progress});`
		};
	}

	/** A step of the person: the new card rises in, and takes the focus if the story had it. */
	function go(delta: 1 | -1): void {
		const next = step(clock, delta, now(), timingAt);
		if (next === clock) return;
		const active = document.activeElement;
		focusTitle = active !== null && root?.contains(active) === true;
		clock = next;
	}

	function holdFor(reason: Hold, on: boolean): void {
		clock = hold(clock, reason, on, now());
	}

	// A finger or the mouse held on the card pauses while it stays; its letting go does not step.
	let holdTimer: ReturnType<typeof setTimeout> | undefined;
	let held = false;

	function zoneDown(event: PointerEvent): void {
		if (event.button !== 0) return;
		// A finger's tap brings its mouse events only after it lifted: once a tap past the summary
		// closed the story, their press would land on the view and take the focus the closing
		// gives back to the circle.
		if (event.pointerType !== 'mouse') event.preventDefault();
		(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
		held = false;
		clearTimeout(holdTimer);
		if (waitOf(clock) !== null) return;
		holdTimer = setTimeout(() => {
			held = true;
			holdFor('press', true);
		}, HOLD_MS);
	}

	function zoneUp(event: PointerEvent): void {
		clearTimeout(holdTimer);
		// The rest of the tap that opened the story.
		if (now() - openedAt < SHIELD_MS) return;
		if (held) {
			endHold();
			return;
		}
		const zones = (event.currentTarget as HTMLElement).getBoundingClientRect();
		go(zoneStep(event.clientX - zones.left, zones.width));
	}

	function endHold(): void {
		clearTimeout(holdTimer);
		if (!held) return;
		held = false;
		holdFor('press', false);
	}

	/** A tap on the card beside its buttons, head and tap zones steps by the same rule. */
	function cardClick(event: MouseEvent): void {
		const target = event.target instanceof Element ? event.target : null;
		if (!target || !card) return;
		if (target.closest('button, a, label, input, textarea, [data-story-head], [data-story-taps]')) {
			return;
		}
		const at = now();
		if (at - openedAt < SHIELD_MS || !acceptsTaps(clock, at)) return;
		const box = card.getBoundingClientRect();
		go(zoneStep(event.clientX - box.left, box.width));
	}

	function keydown(event: KeyboardEvent): void {
		if (event.defaultPrevented) return;
		const target = event.target instanceof Element ? event.target : null;
		const where = fromTextField(event.target)
			? 'field'
			: target?.closest('button, a')
				? 'control'
				: 'other';
		const key = storyKey({
			key: event.key,
			repeat: event.repeat,
			target: where,
			modified: event.altKey || event.ctrlKey || event.metaKey
		});
		if (key === null) return;
		event.preventDefault();
		if (key === 'close') onclose();
		else if (key === 'next') go(1);
		else if (key === 'back') go(-1);
		else clock = togglePause(clock, now());
	}

	// What the buttons of a card did.
	let problem = $state<string | null>(null);
	let undoing = $state(false);

	/** The problem under the buttons: the answering store's for a question, else the card's own. */
	const problemLine = $derived.by(() => {
		const question = current?.question;
		const said = question ? answering.problems.get(question.id) : undefined;
		return said ? sentenceText(said, t) : problem;
	});

	/** The card of `key` as it is now. */
	function cardOf(key: string): StoryCard | null {
		return cards.find((found) => found.key === key) ?? null;
	}

	/** Screen readers hear what the card says now: "Danke! …", "Angefragt. Ein Admin gibt es frei." */
	function speak(key: string): void {
		const now = cardOf(key);
		if (now) announce([now.text.lead, now.text.text].filter(Boolean).join(' '));
	}

	/** The card shows still (the place that asked says what went wrong). */
	function stillShows(key: string): () => boolean {
		return () => alive && current?.key === key;
	}

	/** After an action by the keyboard the focus goes to the first button of the card. */
	async function refocus(keyboard: boolean, key: string): Promise<void> {
		await tick();
		if (!keyboard || !alive || current?.key !== key) return;
		const first = card?.querySelector<HTMLElement>('[data-story-acts] :is(button, a)');
		(first ?? card)?.focus({ preventScroll: true });
	}

	function requestProblem(result: RequestResult): string | null {
		switch (result.outcome) {
			case 'requested':
				return null;
			case 'exists':
				return t('portal.book.othersRequest');
			case 'owned':
				return t('recap.offer.owned');
			default: {
				const sentence = outcomeSentence(result.outcome);
				return sentence ? sentenceText(sentence, t) : null;
			}
		}
	}

	async function perform(action: CardAction, text?: string): Promise<void> {
		const shownCard = current;
		if (!shownCard) return;
		const { key, item } = shownCard;
		const active = document.activeElement;
		const keyboard =
			active !== null && active.closest('[data-story-acts]') !== null && active !== document.body;
		const editions = item.book?.asin ? [item.book.asin] : [];
		problem = null;
		switch (action.kind) {
			case 'listen':
				// The link opens Audiobookshelf; the card waits for the person to come back.
				clock = act(clock, now());
				return;
			case 'yes':
			case 'no': {
				const question = shownCard.question;
				if (!question) return;
				clock = act(clock, now());
				const done = await answer(question, action.kind, {
					quiet: true,
					text: text ?? null,
					editions,
					stays: stillShows(key)
				});
				if (!done) return;
				noteQuestion(done.question);
				if (!alive) return;
				if (current?.key === key) riseAgain();
				await tick();
				speak(key);
				await refocus(keyboard, key);
				return;
			}
			case 'change': {
				const question = shownCard.question;
				if (!question) return;
				clock = act(clock, now());
				const open = await reopen(question, { editions });
				if (!open) return;
				noteQuestion(open);
				if (!alive) return;
				if (current?.key === key) riseAgain();
				await refocus(keyboard, key);
				return;
			}
			case 'request': {
				clock = act(clock, now());
				const result = await requestOffer(item, { shown: stillShows(key) });
				// It went to "Meine Hörbücher": the tab answers (prototype `storyAct`).
				if (result?.outcome === 'requested') pulseTab();
				if (!result || !alive || current?.key !== key) return;
				const said = requestProblem(result);
				if (said) {
					problem = said;
					announce(said);
					return;
				}
				riseAgain();
				await tick();
				speak(key);
				await refocus(keyboard, key);
				return;
			}
			case 'undo': {
				clock = act(clock, now());
				undoing = true;
				const done = await undoOffer(item);
				undoing = false;
				if (!done || !alive) return;
				if (current?.key === key) riseAgain();
				announce(t('recap.offer.undone'));
				await refocus(keyboard, key);
				return;
			}
			case 'dismiss':
				// Kept on the server; the next card comes as after a tap on the right.
				void dismissOffer(item);
				go(1);
				return;
		}
	}

	/**
	 * "Zu meinen Hörbüchern": the cursor moves, the story closes and "Meine Hörbücher" follows
	 * (the frame, `ontomine`). A tap that is the rest of a double tap or comes in the first moment
	 * does nothing.
	 */
	let leaving = false;
	function toMine(event: MouseEvent): void {
		if (leaving || event.detail > 1 || !acceptsTaps(clock, now())) return;
		leaving = true;
		const active = document.activeElement;
		const inside = active !== null && root?.contains(active) === true;
		void leftToMine();
		ontomine(inside);
	}

	/** The segment of card `index`, full (1) to empty (0). */
	function segment(index: number): number {
		if (index < clock.index) return 1;
		if (index > clock.index) return 0;
		return fill(clock, frame);
	}

	const navButton =
		'absolute top-1/2 -mt-6 hidden size-12 place-items-center rounded-full bg-scrim-fg/12 text-scrim-fg desktop:grid';
</script>

<svelte:window onkeydown={keydown} />

<div
	bind:this={root}
	role="dialog"
	aria-modal="true"
	aria-label={t('recap.title')}
	data-story-layer
	class="fixed inset-0 z-30"
>
	<!-- The view darkened; a tap on it closes the story. -->
	<div aria-hidden="true" onclick={onclose} class="absolute inset-0 bg-backdrop"></div>

	<button
		type="button"
		onclick={() => go(-1)}
		aria-label={t('recap.back')}
		class={[navButton, 'left-[calc(50%_-_min(220px,calc(46vh*9/16))_-_76px)]']}
	>
		<ChevronLeft class="size-5.5" strokeWidth={2.4} aria-hidden="true" />
	</button>

	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions (the keys are the window's) -->
	<div
		bind:this={card}
		tabindex="-1"
		onclick={cardClick}
		in:open
		style:background-color={current ? (tints[current.key] ?? null) : null}
		class={[
			'absolute inset-0 flex [touch-action:pan-y_pinch-zoom] flex-col overflow-x-hidden overflow-y-auto px-5 pt-[max(0.75rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))] outline-none select-none',
			'min-[37.5rem]:rounded-sheet min-[37.5rem]:max-desktop:inset-x-[max(20px,calc(50%_-_240px))] min-[37.5rem]:max-desktop:inset-y-[4vh]',
			'desktop:inset-x-0 desktop:inset-y-[4vh] desktop:mx-auto desktop:w-[min(440px,calc(92vh*9/16))]',
			// Only the ground: the words change at once, as in the prototype, so that they never
			// fade into a ground that is still on its way.
			swapping &&
				'transition-[background-color] duration-(--motion-story-colour) ease-(--motion-ease-travel)',
			current ? 'on-cover bg-stage text-scrim-fg' : 'bg-surface-raised text-fg'
		]}
	>
		<div class="grid auto-cols-fr grid-flow-col gap-1" aria-hidden="true">
			{#each { length: count }, index (index)}
				<i class="block h-0.75 overflow-hidden rounded-[2px] bg-fg/30">
					<b class="block h-full origin-left bg-fg" style:transform={`scaleX(${segment(index)})`}
					></b>
				</i>
			{/each}
		</div>

		<div data-story-head class="relative z-2 mt-3 flex items-center gap-2.5">
			<span
				class="grid size-8 shrink-0 place-items-center rounded-full bg-accent text-accent-fg"
				aria-hidden="true"
			>
				<svg viewBox="0 0 24 24" fill="currentColor" class="size-4">
					<rect x="1" y="9" width="4" height="13" rx="1.1" />
					<rect x="7.3" y="2" width="4" height="20" rx="1.1" />
					<rect x="13.6" y="6" width="4" height="16" rx="1.1" />
					<rect x="19.9" y="13" width="3.1" height="9" rx="1.1" />
				</svg>
			</span>
			<p class="min-w-0 flex-1 text-sm leading-snug font-semibold text-fg">
				{t('recap.title')}
				{#if day}<small class="block text-xs font-normal text-fg-muted">{day}</small>{/if}
			</p>
			{#if pauseShown(clock)}
				{@const still = paused(clock)}
				<button
					type="button"
					onclick={() => (clock = togglePause(clock, now()))}
					aria-label={t(still ? 'recap.play' : 'recap.pause')}
					class="grid size-11 shrink-0 place-items-center text-fg"
				>
					{#if still}
						<Play class="size-5.5" fill="currentColor" strokeWidth={0} aria-hidden="true" />
					{:else}
						<Pause class="size-5.5" fill="currentColor" strokeWidth={0} aria-hidden="true" />
					{/if}
				</button>
			{/if}
			<button
				type="button"
				onclick={onclose}
				aria-label={t('portal.book.close')}
				class="-mr-2.5 grid size-11 shrink-0 place-items-center text-fg"
			>
				<X class="size-5.5" strokeWidth={2.4} aria-hidden="true" />
			</button>
		</div>

		<!-- Left 30 % back, the rest forward; the head and the buttons stay free. -->
		<div
			data-story-taps
			aria-hidden="true"
			onpointerdown={zoneDown}
			onpointerup={zoneUp}
			onpointercancel={endHold}
			onlostpointercapture={endHold}
			class="absolute inset-x-0 top-[90px] bottom-[150px] z-1"
		></div>

		<div class="flex flex-[1_0_auto] flex-col justify-center py-4">
			{#key `${clock.shownAt}:${retold.count}`}
				<div in:rise|global={{ arrival }}>
					{#if current}
						<StoryBody card={current} />
					{:else}
						<StorySummary
							{rows}
							title={summaryTitle(shown.since, shown.loadedAt, {
								locale: i18n.locale,
								translate: t
							})}
						/>
					{/if}
				</div>
			{/key}
		</div>

		{#if current}
			<div data-story-acts>
				<StoryActions
					card={current}
					hint={hintKey ? t(hintKey) : null}
					problem={problemLine}
					{undoing}
					ready={() => acceptsTaps(clock, now())}
					onact={(action, text) => void perform(action, text)}
					onfield={() => (clock = act(clock, now()))}
					onhold={holdFor}
				/>
			</div>
		{:else}
			<!-- The summary's one button; the mouse over it and the focus on it hold its time too. -->
			<div
				data-story-acts
				role="group"
				onpointerenter={(event) => event.pointerType === 'mouse' && holdFor('hover', true)}
				onpointerleave={(event) => event.pointerType === 'mouse' && holdFor('hover', false)}
				onfocusin={() => holdFor('focus', true)}
				onfocusout={() => holdFor('focus', false)}
				class="relative z-2 grid"
			>
				<button type="button" onclick={toMine} class={lightButton}>
					{t('recap.summary.toMine')}
				</button>
			</div>
		{/if}
	</div>

	<button
		type="button"
		onclick={() => go(1)}
		aria-label={t('recap.next')}
		class={[navButton, 'left-[calc(50%_+_min(220px,calc(46vh*9/16))_+_28px)]']}
	>
		<ChevronRight class="size-5.5" strokeWidth={2.4} aria-hidden="true" />
	</button>
</div>
