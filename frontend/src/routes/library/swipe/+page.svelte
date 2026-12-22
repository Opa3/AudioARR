<script lang="ts">
	import { resolve } from '$app/paths';
	import { askLibraryCheck } from '#lib/api/ai.ts';
	import { ApiError } from '#lib/api/client.ts';
	import { moveCodes, type MoveCode, type MoveNote, type MoveStep } from '#lib/api/moves.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { checkLibrary, type ReviewItem } from '#lib/api/review.ts';
	import {
		dealCards,
		decideCard,
		getSwipeStatus,
		listApproved,
		moveApproved,
		prepareDeck,
		type SwipeCard as Card,
		type SwipeRun,
		type SwipeStatus
	} from '#lib/api/swipe.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import SwipeCard from '#lib/library/SwipeCard.svelte';
	import {
		actionOf,
		dragOutcome,
		dragProgress,
		dragTilt,
		keyAction,
		mergeDeck,
		needsSecondLook,
		waitsForChecks,
		type SwipeAction
	} from '#lib/library/swipe.ts';
	import { swipeable } from '#lib/library/swipeable.ts';
	import { ArrowLeft, Check, Clock, Sparkles, Undo2, X } from '@lucide/svelte';
	import { onMount } from 'svelte';

	/** Cards asked for at once, and how few may be left before the next ones are asked for. */
	const WINDOW = 6;
	const LOW = 2;
	const POLL_MS = 3000;
	const PREPARE_EVERY_MS = 60_000;
	const LEAVE_MS = 220;
	const HISTORY = 50;

	type Decided = Exclude<SwipeAction, 'undo'>;

	let cards = $state<Card[]>([]);
	let status = $state<SwipeStatus | null>(null);
	let loaded = $state(false);
	let problem = $state<string | null>(null);
	/** Why the card on top did not go to the right. */
	let hint = $state<string | null>(null);
	/** The card whose swipe to the right has to be repeated (the model doubts the book). */
	let confirming = $state<number | null>(null);
	/** Put aside for later, until the page is left. */
	let aside = $state<number[]>([]);
	let showUnchecked = $state(false);
	let history = $state<{ card: Card; action: Decided }[]>([]);

	let drag = $state({ x: 0, y: 0, active: false });
	let leaving = $state<'left' | 'right' | 'down' | null>(null);
	let busy = $state(false);
	let width = $state(0);
	let asking = $state<number | null>(null);

	let pile = $state<ReviewItem[] | null>(null);
	let pileOpen = $state(false);
	let moving = $state(false);
	let moved = $state<SwipeRun | null>(null);

	/** Decided here; an answer of the server that is still on its way may deal them again.
	 * Only read when cards arrive, so nothing has to react to it. */
	// eslint-disable-next-line svelte/prefer-svelte-reactivity
	const gone = new Set<number>();
	/** Decisions reach the server in the order they were made. */
	let sending: Promise<void> = Promise.resolve();
	let dealing = 0;
	let preparedAt = 0;
	/** Counts the polls, so the next one is planned even when one failed. */
	let polls = $state(0);

	const idOf = (card: Card): number => card.item.library_item_id;
	const top = $derived(cards[0] ?? null);
	const calm =
		typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

	function fail(cause: unknown): void {
		problem = problemOf(cause).message ?? t('error.network');
	}

	/** Ask for the next cards. `fresh`: forget the ones on screen (they changed on the server). */
	async function deal(fresh = false): Promise<void> {
		const ticket = ++dealing;
		try {
			const deck = await dealCards({ limit: WINDOW, exclude: aside, unchecked: showUnchecked });
			// A newer request is on its way: its answer counts.
			if (ticket !== dealing) return;
			cards = mergeDeck(fresh ? [] : cards, deck.cards, gone);
			status = deck.status;
			problem = null;
			if (fresh) {
				hint = null;
				confirming = null;
			}
		} catch (cause) {
			fail(cause);
		} finally {
			loaded = true;
		}
	}

	async function prepare(): Promise<void> {
		preparedAt = Date.now();
		try {
			status = await prepareDeck();
		} catch {
			// The deck works without checks ahead; dealing reports what is wrong.
		}
	}

	async function poll(): Promise<void> {
		try {
			const before = status?.ready;
			const next = await getSwipeStatus();
			status = next;
			// More cards to deal, or one on screen whose check just came through.
			const unchecked = cards.some(
				(card) => card.ai_state === 'running' || card.ai_state === 'none'
			);
			if (next.ready !== before && (cards.length < WINDOW || unchecked)) await deal();
			// The checks ahead stop at a limit or when the provider fails: start them again.
			if (
				waitsForChecks(next) &&
				next.checking === 0 &&
				Date.now() - preparedAt > PREPARE_EVERY_MS
			) {
				await prepare();
			}
		} catch {
			// Asked again in a moment.
		} finally {
			polls += 1;
		}
	}

	// While the model still has cards to check, look every few seconds for the ones it finished.
	$effect(() => {
		void polls;
		if (!status || !waitsForChecks(status)) return;
		const timer = setTimeout(() => void poll(), POLL_MS);
		return () => clearTimeout(timer);
	});

	function wait(ms: number): Promise<void> {
		return new Promise((done) => setTimeout(done, ms));
	}

	function putBack(card: Card): void {
		cards = [card, ...cards.filter((other) => idOf(other) !== idOf(card))];
	}

	async function act(action: SwipeAction): Promise<void> {
		if (busy) return;
		if (action === 'undo') return undo();
		const card = top;
		if (!card) return;
		const id = idOf(card);
		if (action === 'approve') {
			if (!card.step.can_move) {
				hint = refusal(card.step);
				return;
			}
			if (needsSecondLook(card) && confirming !== id) {
				confirming = id;
				hint = t('swipe.secondLook');
				return;
			}
		}
		busy = true;
		leaving = action === 'approve' ? 'right' : action === 'keep' ? 'left' : 'down';
		await wait(calm ? 0 : LEAVE_MS);
		cards = cards.filter((other) => idOf(other) !== id);
		leaving = null;
		drag = { x: 0, y: 0, active: false };
		hint = null;
		confirming = null;
		moved = null;
		history = [...history.slice(1 - HISTORY), { card, action }];
		busy = false;
		if (action === 'later') {
			aside = [...aside, id];
			if (cards.length < LOW) void deal();
		} else {
			gone.add(id);
			// The next cards are asked for once the server knows the decision, so its count of
			// what is left is right.
			sending = sending
				.then(() => send(card, action))
				.then(() => (cards.length < LOW ? deal() : undefined));
		}
	}

	async function send(card: Card, decision: 'approve' | 'keep'): Promise<void> {
		const id = idOf(card);
		try {
			const answer = await decideCard(id, decision);
			status = answer.status;
			pile = null;
			if (!answer.accepted && answer.step) {
				// The disk said no after all: the card is back and says why.
				gone.delete(id);
				history = history.filter((entry) => entry.card !== card);
				putBack({ ...card, step: answer.step });
				hint = refusal(answer.step);
			}
		} catch (cause) {
			gone.delete(id);
			history = history.filter((entry) => entry.card !== card);
			if (cause instanceof ApiError && (cause.status === 404 || cause.status === 409)) {
				// The proposal is gone (the library was checked again meanwhile): deal anew.
				await deal(true);
			} else {
				putBack(card);
			}
			fail(cause);
		}
	}

	function undo(): void {
		const last = history.at(-1);
		if (!last) return;
		history = history.slice(0, -1);
		const id = idOf(last.card);
		hint = null;
		confirming = null;
		if (last.action === 'later') {
			aside = aside.filter((other) => other !== id);
			putBack(last.card);
			return;
		}
		sending = sending.then(async () => {
			try {
				const answer = await decideCard(id, 'reset');
				status = answer.status;
				pile = null;
				gone.delete(id);
				putBack(last.card);
			} catch (cause) {
				history = [...history, last];
				fail(cause);
			}
		});
	}

	function dragged(dx: number, dy: number): void {
		if (!busy) drag = { x: dx, y: dy, active: true };
	}

	function dropped(dx: number, dy: number, velocity: number, cardWidth: number): void {
		const direction = dragOutcome(dx, dy, cardWidth, velocity);
		if (direction === null) {
			drag = { x: 0, y: 0, active: false };
			return;
		}
		const before = top;
		void act(actionOf(direction)).then(() => {
			// Refused (not movable, or the second look): the card swings back.
			if (top === before) drag = { x: 0, y: 0, active: false };
		});
	}

	async function ask(card: Card): Promise<void> {
		const id = idOf(card);
		asking = id;
		try {
			await askLibraryCheck([id]);
			cards = cards.map((other) =>
				idOf(other) === id ? { ...other, ai_state: 'running' as const } : other
			);
			status = await getSwipeStatus();
		} catch (cause) {
			fail(cause);
		} finally {
			asking = null;
		}
	}

	/** A book or a volume number from the model's advice was taken over: the proposal of the
	 * card changed, so everything is dealt anew and the folder is checked again. */
	async function adviceApplied(what: 'link' | 'position'): Promise<void> {
		try {
			// A link checks the library on the server; a new volume number does not.
			if (what === 'position') await checkLibrary();
			await deal(true);
			// With a provider the card is away until the model has seen the new link.
			if (what === 'link') hint = t('swipe.ai.relinked');
			await prepare();
		} catch (cause) {
			fail(cause);
		}
	}

	async function toggleUnchecked(): Promise<void> {
		showUnchecked = !showUnchecked;
		await deal(true);
	}

	async function showAside(): Promise<void> {
		aside = [];
		await deal(true);
	}

	async function loadPile(): Promise<void> {
		try {
			pile = await listApproved();
		} catch (cause) {
			fail(cause);
		}
	}

	async function takeBack(item: ReviewItem): Promise<void> {
		try {
			const answer = await decideCard(item.library_item_id, 'reset');
			status = answer.status;
			gone.delete(item.library_item_id);
			history = history.filter((entry) => idOf(entry.card) !== item.library_item_id);
			await Promise.all([loadPile(), deal()]);
		} catch (cause) {
			fail(cause);
		}
	}

	async function startMove(): Promise<void> {
		moving = true;
		try {
			await sending;
			moved = await moveApproved();
			status = moved.status;
			// A book the run refuses is a card again.
			gone.clear();
			history = [];
			pile = null;
			pileOpen = false;
			await deal(true);
		} catch (cause) {
			fail(cause);
		} finally {
			moving = false;
		}
	}

	function noteText(note: MoveNote): string {
		if ((moveCodes as readonly string[]).includes(note.code)) {
			const text = t(`moves.code.${note.code as MoveCode}` as MessageKey);
			return note.detail ? `${text} (${note.detail})` : text;
		}
		return t(`moves.warning.${note.code}` as MessageKey, { detail: note.detail });
	}

	/** Why a card does not go to the right, in the words of the dry run. */
	function refusal(step: MoveStep): string {
		const reasons = step.problems.map(noteText).join(' · ');
		return reasons ? `${t('swipe.card.blocked')}: ${reasons}` : t('swipe.refused');
	}

	function onkeydown(event: KeyboardEvent): void {
		const action = keyAction(event);
		if (!action) return;
		event.preventDefault();
		void act(action);
	}

	onMount(async () => {
		await prepare();
		await deal();
	});

	$effect(() => {
		if (pileOpen && pile === null) void loadPile();
	});

	const cardStyle = $derived.by(() => {
		if (leaving) {
			const x = leaving === 'right' ? '130%' : leaving === 'left' ? '-130%' : '0';
			const y = leaving === 'down' ? '30%' : '0';
			const tilt = leaving === 'right' ? 14 : leaving === 'left' ? -14 : 0;
			return `transform: translate(${x}, ${y}) rotate(${tilt}deg); opacity: 0; transition: transform ${LEAVE_MS}ms ease-in, opacity ${LEAVE_MS}ms ease-in;`;
		}
		if (drag.active) {
			return `transform: translate(${drag.x}px, ${drag.y * 0.15}px) rotate(${dragTilt(drag.x, width)}deg); transition: none;`;
		}
		return 'transform: none; transition: transform 180ms ease-out;';
	});
	const pull = $derived(drag.active ? dragProgress(drag.x, width) : 0);

	/** Unchecked cards wait, and they are hidden. */
	const hiddenUnchecked = $derived(
		!!status && status.ai_configured && !showUnchecked && status.ready < status.waiting
	);

	const roundClass =
		'grid place-items-center rounded-full border-2 bg-surface-raised shadow-sm transition-transform active:scale-95 disabled:opacity-40';
	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const primaryClass =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
</script>

<svelte:window {onkeydown} />

<!-- On a phone one short line, so the card starts as high up as it can. -->
<header class="mb-3 flex items-center gap-1 md:hidden">
	<a
		href={resolve('/library/review')}
		aria-label={t('swipe.back')}
		class="-ml-2 grid size-9 place-items-center rounded-md text-fg-muted hover:bg-surface-sunken"
	>
		<ArrowLeft class="size-5" aria-hidden="true" />
	</a>
	<h1 class="font-title text-[1.5rem] leading-tight font-medium">{t('swipe.title')}</h1>
</header>
<div class="hidden md:block">
	<p class="mb-2">
		<a
			href={resolve('/library/review')}
			class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
		>
			<ArrowLeft class="size-4" aria-hidden="true" />
			{t('swipe.back')}
		</a>
	</p>
	<PageHeader title={t('swipe.title')} />
</div>

<!-- Clipped at the edge of the screen, so a card that flies out adds no sideways scrolling. -->
<div class="-mx-4 overflow-x-clip px-4 md:-mx-8 md:px-8">
	<div class="mx-auto flex max-w-xl flex-col gap-4" data-page="narrow">
		<p class="hidden text-sm text-fg-muted md:block">{t('swipe.help')}</p>

		{#if status}
			<div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
				<span>{t('swipe.left', { count: status.waiting })}</span>
				{#if status.ai_configured && status.waiting > 0}
					<span class="inline-flex items-center gap-1 text-fg-muted">
						<Sparkles
							class={waitsForChecks(status) ? 'size-4 animate-pulse' : 'size-4'}
							aria-hidden="true"
						/>
						{t('swipe.ai.progress', { ready: status.ready, total: status.waiting })}
					</span>
				{/if}
				{#if status.approved > 0}
					<span class="ml-auto flex flex-wrap items-center gap-2">
						<span class="font-medium text-ok">{t('swipe.pile', { count: status.approved })}</span>
						<button type="button" onclick={startMove} disabled={moving} class={primaryClass}>
							{moving ? t('swipe.moving') : t('swipe.move', { count: status.approved })}
						</button>
					</span>
				{/if}
			</div>
			{#if status.ai_limit && status.ready < status.waiting}
				<p class="text-sm text-warn">{t('swipe.ai.limit', { reason: status.ai_limit })}</p>
			{/if}
		{/if}

		{#if moved}
			<div class="grid gap-1 rounded-lg border border-border bg-surface-raised p-3 text-sm">
				{#if moved.run}
					<p class="text-ok" role="status">
						{t('swipe.moved', { count: moved.run.total })}
						<a href={resolve('/library/moves')} class="link">
							{t('moves.showRun')}
						</a>
					</p>
				{:else}
					<p class="text-warn" role="status">{t('swipe.movedNone')}</p>
				{/if}
				{#if moved.refused.length > 0}
					<p class="text-warn">{t('swipe.movedRefused')}</p>
					<ul class="grid gap-1 pl-4">
						{#each moved.refused as step (step.library_item_id)}
							<li class="list-disc break-words">
								{step.source}
								<span class="text-danger">{step.problems.map(noteText).join(' · ')}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/if}

		{#if problem}
			<p class="text-danger" role="alert">{problem}</p>
		{/if}

		{#if top}
			<div class="relative">
				{#if cards.length > 1}
					<div
						class="absolute inset-x-3 top-2 -bottom-2 rounded-2xl border border-border bg-surface-raised opacity-70"
						aria-hidden="true"
					></div>
				{/if}
				{#key idOf(top)}
					<div
						use:swipeable={{ enabled: !busy, onmove: dragged, onend: dropped }}
						bind:clientWidth={width}
						style={cardStyle}
						class="deal relative touch-pan-y rounded-2xl border border-border bg-surface-raised shadow-lg select-none [&_img]:pointer-events-none"
					>
						<span
							class="pointer-events-none absolute top-4 left-4 z-10 -rotate-12 rounded-md border-2 border-ok bg-surface-raised px-2 py-0.5 text-lg font-bold tracking-wide text-ok uppercase"
							style:opacity={drag.x > 0 ? pull : 0}
							aria-hidden="true"
						>
							{t('swipe.approve')}
						</span>
						<span
							class="pointer-events-none absolute top-4 right-4 z-10 rotate-12 rounded-md border-2 border-danger bg-surface-raised px-2 py-0.5 text-lg font-bold tracking-wide text-danger uppercase"
							style:opacity={drag.x < 0 ? pull : 0}
							aria-hidden="true"
						>
							{t('swipe.keep')}
						</span>
						<SwipeCard
							card={top}
							asking={asking === idOf(top)}
							onask={() => void ask(top)}
							onchanged={(what) => adviceApplied(what)}
						/>
					</div>
				{/key}
			</div>
		{:else if !loaded}
			{#if !problem}<p class="text-fg-muted">{t('common.loading')}</p>{/if}
		{:else if status && status.waiting === 0}
			<div
				class="grid justify-items-center gap-3 rounded-2xl border border-dashed border-border px-4 py-10 text-center"
			>
				{#if status.approved > 0}
					<p class="text-lg font-semibold">{t('swipe.done.title')}</p>
					<p class="text-fg-muted">{t('swipe.done.approved')}</p>
					<button type="button" onclick={startMove} disabled={moving} class={primaryClass}>
						{moving ? t('swipe.moving') : t('swipe.move', { count: status.approved })}
					</button>
				{:else}
					<p class="text-fg-muted">{t('swipe.done.empty')}</p>
				{/if}
			</div>
		{:else if status}
			<div
				class="grid justify-items-center gap-3 rounded-2xl border border-dashed border-border px-4 py-10 text-center"
			>
				{#if hiddenUnchecked && waitsForChecks(status)}
					<Sparkles class="size-8 animate-pulse text-accent" aria-hidden="true" />
					<p class="font-medium">{t('swipe.ai.waiting')}</p>
					<p class="text-sm text-fg-muted">{t('swipe.ai.waitingHelp')}</p>
				{/if}
				{#if aside.length > 0}
					<p class="text-fg-muted">{t('swipe.aside', { count: aside.length })}</p>
					<button type="button" onclick={showAside} class={buttonClass}>
						{t('swipe.aside.show')}
					</button>
				{/if}
				{#if hiddenUnchecked}
					<button type="button" onclick={toggleUnchecked} class={buttonClass}>
						{t('swipe.ai.showUnchecked')}
					</button>
				{:else if aside.length === 0}
					<!-- Between a decision and the next cards. -->
					<p class="text-fg-muted">{t('common.loading')}</p>
				{/if}
			</div>
		{/if}

		{#if top || history.length > 0}
			<div
				class="sticky bottom-2 z-20 rounded-2xl border border-border bg-surface-raised/95 px-4 py-2 shadow-lg backdrop-blur md:bottom-4 md:px-6"
			>
				{#if hint}
					<!-- Here, where it is seen on a phone too: the bar stays on screen. -->
					<p class="mb-2 text-center text-sm font-medium text-warn" role="status">{hint}</p>
				{/if}
				<div class="flex items-end justify-between gap-2">
					<button
						type="button"
						onclick={() => act('keep')}
						disabled={!top || busy}
						class="grid justify-items-center gap-1 text-xs font-medium text-danger disabled:text-fg-muted"
					>
						<span class={[roundClass, 'size-12 border-danger md:size-14']}>
							<X class="size-6 md:size-7" aria-hidden="true" />
						</span>
						{t('swipe.keep')}
					</button>
					<button
						type="button"
						onclick={() => act('undo')}
						disabled={history.length === 0 || busy}
						class="grid justify-items-center gap-1 text-xs text-fg-muted disabled:opacity-50"
					>
						<span class={[roundClass, 'size-10 border-border md:size-11']}>
							<Undo2 class="size-5" aria-hidden="true" />
						</span>
						{t('swipe.undo')}
					</button>
					<button
						type="button"
						onclick={() => act('later')}
						disabled={!top || busy}
						class="grid justify-items-center gap-1 text-xs text-fg-muted disabled:opacity-50"
					>
						<span class={[roundClass, 'size-10 border-border md:size-11']}>
							<Clock class="size-5" aria-hidden="true" />
						</span>
						{t('swipe.later')}
					</button>
					<button
						type="button"
						onclick={() => act('approve')}
						disabled={!top || busy || !top.step.can_move}
						class="grid justify-items-center gap-1 text-xs font-medium text-ok disabled:text-fg-muted"
					>
						<span class={[roundClass, 'size-12 border-ok md:size-14']}>
							<Check class="size-6 md:size-7" aria-hidden="true" />
						</span>
						{t('swipe.approve')}
					</button>
				</div>
				<p class="mt-2 hidden text-center text-xs text-fg-muted md:block">{t('swipe.keys')}</p>
			</div>
		{/if}

		<div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
			{#if status && status.ai_configured && showUnchecked}
				<button type="button" onclick={toggleUnchecked} class="link">
					{t('swipe.ai.hideUnchecked')}
				</button>
			{:else if top && status && hiddenUnchecked && !waitsForChecks(status)}
				<button type="button" onclick={toggleUnchecked} class="link">
					{t('swipe.ai.showUnchecked')}
				</button>
			{/if}
			{#if top && aside.length > 0}
				<button type="button" onclick={showAside} class="link">
					{t('swipe.aside', { count: aside.length })}
				</button>
			{/if}
			<a href={resolve('/library/review')} class="ml-auto link">
				{t('swipe.list')}
			</a>
		</div>

		{#if status && status.approved > 0}
			<details
				bind:open={pileOpen}
				class="rounded-lg border border-border bg-surface-raised text-sm"
			>
				<summary class="cursor-pointer px-4 py-2 font-medium">
					{t('swipe.pile.show')} ({status.approved})
				</summary>
				{#if pile}
					<ul class="divide-y divide-border border-t border-border">
						{#each pile as item (item.library_item_id)}
							<li class="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-2">
								<div class="grid min-w-0 flex-1 basis-56 gap-0.5">
									<span class="break-words">{item.path}</span>
									<span class="break-words text-fg-muted">→ {item.expected_path}</span>
								</div>
								<button type="button" onclick={() => takeBack(item)} class={buttonClass}>
									{t('swipe.pile.takeBack')}
								</button>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="border-t border-border px-4 py-2 text-fg-muted">{t('common.loading')}</p>
				{/if}
			</details>
		{/if}

		<!-- On a phone the card needs the room at the top. -->
		<p class="text-xs text-fg-muted md:hidden">{t('swipe.helpShort')}</p>
	</div>
</div>

<style>
	@media (prefers-reduced-motion: no-preference) {
		.deal {
			animation: deal 160ms ease-out;
		}
	}

	@keyframes deal {
		from {
			opacity: 0.4;
			scale: 0.97;
		}
	}
</style>
