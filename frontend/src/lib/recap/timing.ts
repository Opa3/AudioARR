import type { MessageKey } from '#lib/i18n/translate.ts';

/*
 * The clock of the story "Seit deinem letzten Besuch" (prototype-spec §10.5, §10.6, §14.4): how
 * long a card shows, when it waits for the person, what pauses it, and which card comes next. No
 * timers in here: every function takes "now" (`performance.now()`) and gives the next state, and
 * the story drives it with `requestAnimationFrame` (`tick`) and the person's taps and keys. A
 * function gives back the same object when nothing changed.
 */

/** How long a card shows before the next one comes by itself. */
export const CARD_MS = 5000;
/** How long the bar of the summary fills; the summary never goes on or closes by itself. */
export const SUMMARY_MS = 6000;
/** A finger or the mouse held this long on the tap zones pauses, until it lets go. */
export const HOLD_MS = 450;
/** The buttons of a card ignore taps this long after it appeared (the rest of a double tap). */
export const CARD_GUARD_MS = 400;
/** A card's content does not fit when it is taller than the card by more than this (px). */
export const OVERFLOW_PX = 16;
/** A tap on the left part of the card (30 %) goes back, on the rest forward. */
export const BACK_SHARE = 0.3;

/** What the clock needs to know about a card. */
export interface CardTiming {
	/** The summary: 6 s, never advances or closes by itself, no pause button, no hint. */
	summary: boolean;
	/** An open question, or an offer not requested yet: it waits for the person. */
	asks: boolean;
}

/**
 * What stops the time of a card while it lasts: the pause button (also Space and K), a finger or
 * the mouse held on the tap zones, the mouse over the buttons, the focus in them.
 */
export type Hold = 'button' | 'press' | 'hover' | 'focus';

/**
 * Why a card waits (its bar full, no pause button, no step by itself): it asks the person, the
 * person acted on it, reduced motion is on (every card waits), or its content does not fit.
 */
export type Wait = 'asks' | 'acted' | 'reduced' | 'overflow';

/** How the card came: the story opened (scale in), a step of the person (rise), by itself (still). */
export type Arrival = 'open' | 'user' | 'auto';

/** How the person points: touch, a mouse below 900 px, a mouse with the arrow buttons from 900 px. */
export type InputKind = 'touch' | 'mouse' | 'arrows';

export interface StoryClock {
	/** The card shown, from 0; the last one is the summary. */
	readonly index: number;
	/** How many cards, the summary included. */
	readonly count: number;
	/** The facts of the card shown. */
	readonly card: CardTiming;
	/** Reduced motion: nothing moves, every card waits. */
	readonly reduced: boolean;
	/** The person acted on the card in this showing (answered, asked for it, "Jetzt hören"). */
	readonly acted: boolean;
	/** The card's content does not fit (measured by the story). */
	readonly overflow: boolean;
	readonly holds: readonly Hold[];
	/** How much of the card's time ran before `since`, in ms. */
	readonly ran: number;
	/** Since when the time runs, or null while it stands. */
	readonly since: number | null;
	/** When the card appeared: its buttons ignore taps for `CARD_GUARD_MS`. */
	readonly shownAt: number;
	readonly arrival: Arrival;
	/** Forward past the summary, X, Esc, Back: the story is over. */
	readonly closed: boolean;
}

/** Why the card waits, or null while its time may run. */
export function waitOf(clock: StoryClock): Wait | null {
	if (clock.card.asks && !clock.card.summary) return 'asks';
	if (clock.acted) return 'acted';
	if (clock.reduced) return 'reduced';
	if (clock.overflow && !clock.card.summary) return 'overflow';
	return null;
}

/** The time of the card shown. */
export function cardMs(clock: StoryClock): number {
	return clock.card.summary ? SUMMARY_MS : CARD_MS;
}

function elapsed(clock: StoryClock, now: number): number {
	const running = clock.since === null ? 0 : Math.max(0, now - clock.since);
	return Math.min(cardMs(clock), clock.ran + running);
}

/** The time has what it needs to run. */
function mayRun(clock: StoryClock): boolean {
	return (
		!clock.closed && waitOf(clock) === null && clock.holds.length === 0 && clock.ran < cardMs(clock)
	);
}

/** The clock with `change`, the time that ran so far kept, and running again where it may. */
function rebuild(clock: StoryClock, change: Partial<StoryClock>, now: number): StoryClock {
	const next: StoryClock = {
		...clock,
		...change,
		ran: change.ran ?? elapsed(clock, now),
		since: null
	};
	return mayRun(next) ? { ...next, since: now } : next;
}

/** Another card comes into view, from the start of its time. */
function show(
	clock: StoryClock,
	index: number,
	arrival: Arrival,
	card: CardTiming,
	now: number
): StoryClock {
	return rebuild(
		clock,
		{ index, card, arrival, acted: false, overflow: false, holds: [], ran: 0, shownAt: now },
		now
	);
}

/** The story opens at `index` (the circle tapped). */
export function startClock(input: {
	count: number;
	index: number;
	card: CardTiming;
	reduced: boolean;
	now: number;
}): StoryClock {
	const count = Math.max(1, input.count);
	const base: StoryClock = {
		index: Math.min(Math.max(0, input.index), count - 1),
		count,
		card: input.card,
		reduced: input.reduced,
		acted: false,
		overflow: false,
		holds: [],
		ran: 0,
		since: null,
		shownAt: input.now,
		arrival: 'open',
		closed: false
	};
	return rebuild(base, { ran: 0 }, input.now);
}

/** How full the bar of the card shown is, 0 to 1. A card that waits shows it full. */
export function fill(clock: StoryClock, now: number): number {
	if (waitOf(clock) !== null) return 1;
	return elapsed(clock, now) / cardMs(clock);
}

/** The time of the card runs (the story asks for frames while it does). */
export function running(clock: StoryClock): boolean {
	return clock.since !== null;
}

/** A hold stops the time of a card that does not wait: the pause button says "Weiter abspielen". */
export function paused(clock: StoryClock): boolean {
	return waitOf(clock) === null && clock.holds.length > 0;
}

/** The pause button shows: not on the summary, not while the card waits. */
export function pauseShown(clock: StoryClock): boolean {
	return !clock.closed && !clock.card.summary && waitOf(clock) === null;
}

/**
 * A frame: when the card's time ran out, the next card comes by itself (without the rise). The
 * summary stays full and never closes.
 */
export function tick(
	clock: StoryClock,
	now: number,
	next: (index: number) => CardTiming
): StoryClock {
	if (clock.since === null || elapsed(clock, now) < cardMs(clock)) return clock;
	if (clock.card.summary || clock.index + 1 >= clock.count) return rebuild(clock, {}, now);
	return show(clock, clock.index + 1, 'auto', next(clock.index + 1), now);
}

/**
 * A step of the person (a tap on the right or left, the arrow keys, Enter, the arrow buttons):
 * before the first card the first shows again, past the summary the story closes.
 */
export function step(
	clock: StoryClock,
	delta: 1 | -1,
	now: number,
	next: (index: number) => CardTiming
): StoryClock {
	if (clock.closed) return clock;
	const target = clock.index + delta;
	if (target >= clock.count) return closeClock(clock, now);
	const index = Math.max(0, target);
	return show(clock, index, 'user', next(index), now);
}

/** Something starts (`on`) or stops holding the time. */
export function hold(clock: StoryClock, reason: Hold, on: boolean, now: number): StoryClock {
	const has = clock.holds.includes(reason);
	if (has === on || clock.closed) return clock;
	const holds = on ? [...clock.holds, reason] : clock.holds.filter((held) => held !== reason);
	return rebuild(clock, { holds }, now);
}

/** The pause button, Space and K: pause or go on. Nothing while the card waits. */
export function togglePause(clock: StoryClock, now: number): StoryClock {
	if (waitOf(clock) !== null) return clock;
	return hold(clock, 'button', !clock.holds.includes('button'), now);
}

/** The person acted on the card shown: it waits for them now. */
export function act(clock: StoryClock, now: number): StoryClock {
	if (clock.acted || clock.closed) return clock;
	return rebuild(clock, { acted: true }, now);
}

/** The facts of the card shown changed: answered, or asking again after "Antwort ändern". */
export function retell(clock: StoryClock, card: CardTiming, now: number): StoryClock {
	if (card.asks === clock.card.asks && card.summary === clock.card.summary) return clock;
	return rebuild(clock, { card }, now);
}

/** The story measured the card: its content does (not) fit. Never for the summary. */
export function overflowed(clock: StoryClock, overflow: boolean, now: number): StoryClock {
	if (clock.overflow === overflow || clock.card.summary) return clock;
	return rebuild(clock, { overflow }, now);
}

/** The buttons of the card shown take taps: the card has been there for `CARD_GUARD_MS`. */
export function acceptsTaps(clock: StoryClock, now: number): boolean {
	return now - clock.shownAt >= CARD_GUARD_MS;
}

/** X, Esc, Back, the backdrop: the time stops for good. */
export function closeClock(clock: StoryClock, now: number): StoryClock {
	if (clock.closed) return clock;
	return rebuild(clock, { closed: true }, now);
}

/** Touch, a mouse below 900 px, or a mouse from 900 px, where the arrow buttons stand. */
export function inputKind({ fine, wide }: { fine: boolean; wide: boolean }): InputKind {
	if (fine && wide) return 'arrows';
	return fine ? 'mouse' : 'touch';
}

const ASK_HINT: Record<InputKind, MessageKey> = {
	arrows: 'recap.hint.askArrows',
	mouse: 'recap.hint.askMouse',
	touch: 'recap.hint.askTouch'
};

const ON_HINT: Record<InputKind, MessageKey> = {
	arrows: 'recap.hint.arrows',
	mouse: 'recap.hint.mouse',
	touch: 'recap.hint.touch'
};

/**
 * The line under the buttons of a card that waits: how to go on, for the way the person points.
 * A card that asks says "Antworte oder …"; the summary has none.
 */
export function hintOf(clock: StoryClock, input: InputKind): MessageKey | null {
	const wait = waitOf(clock);
	if (wait === null || clock.card.summary) return null;
	return wait === 'asks' ? ASK_HINT[input] : ON_HINT[input];
}

/** What a key does in the story. */
export type StoryKey = 'close' | 'next' | 'back' | 'pause';

/**
 * A key pressed in the story: Esc closes; the arrows step (a held key does not repeat); Enter
 * steps forward and Space or K pause, unless the focus is on a button or a link, which take them
 * themselves. In a text field (the answer to an admin's question) every key is the field's. With
 * Alt, Ctrl or Meta it is the browser's (Alt+Left goes back, Ctrl+K searches).
 */
export function storyKey({
	key,
	repeat,
	target,
	modified = false
}: {
	key: string;
	repeat: boolean;
	/** Where the focus is: a text field, a button or link, or anything else. */
	target: 'field' | 'control' | 'other';
	/** Alt, Ctrl or Meta is held. */
	modified?: boolean;
}): StoryKey | null {
	if (target === 'field' || modified) return null;
	if (key === 'Escape') return 'close';
	if (repeat) return null;
	if (key === 'ArrowRight') return 'next';
	if (key === 'ArrowLeft') return 'back';
	if (target === 'control') return null;
	if (key === ' ' || key.toLowerCase() === 'k') return 'pause';
	if (key === 'Enter') return 'next';
	return null;
}

/** A tap at `x` on a card `width` wide: back on the left 30 %, else forward. */
export function zoneStep(x: number, width: number): 1 | -1 {
	return x < width * BACK_SHARE ? -1 : 1;
}
