import { problemOf, type Problem } from '#lib/api/problems.ts';
import {
	cancelWish,
	createWish,
	restoreWish,
	undoWish,
	type NewWish,
	type Wish
} from '#lib/api/wishes.ts';
import { refreshBadge } from '#lib/app/badge.svelte.ts';
import { me, refreshMe } from '#lib/app/me.svelte.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';
import { quotaSentence } from '#lib/portal/quota.ts';
import { toast } from '#lib/portal/toast.svelte.ts';
import { tips } from '#lib/tour/tips.svelte.ts';
import { reloadWatching } from '#lib/watchlist/watching.svelte.ts';
import { SvelteSet } from 'svelte/reactivity';
import { sentenceText, type Sentence } from './actions.ts';
import { armTabFlight, cancelTabFlight, disarmTabFlight } from './fly.ts';
import { rememberWish, withdrawnHere } from './known.svelte.ts';

/*
 * Asking for a book and taking it back, from the book (portal prototype "Buch als Bühne",
 * docs/portal.md): "Anfragen" with a spinner, then the toast "Angefragt" with "Rückgängig" for
 * 6 seconds; "Anfrage zurückziehen" at once, with the toast "Anfrage zurückgezogen" and its own
 * "Rückgängig". The work lives here and not in the book, so that closing the sheet during the
 * spinner still asks and the toast still comes. What a book learns goes to `knownWishes`, which
 * the open book and every cover under it follow.
 */

/** Books (the edition asked for) whose "Anfragen" is on its way. */
export const requesting = new SvelteSet<string>();

/**
 * How "Anfragen" ended: asked for; the book was in the library or asked for already (the book
 * loads again and shows that); a limit of the person left no room; the server could not be
 * reached; or something else went wrong.
 */
export type RequestOutcome = 'requested' | 'owned' | 'exists' | 'limit' | 'offline' | 'failed';

export type RequestResult =
	| { outcome: 'requested'; wish: Wish }
	| { outcome: Exclude<RequestOutcome, 'requested'>; problem: Problem };

export interface BookRequest {
	/** The edition asked for. */
	asin: string;
	/** Every edition of the book: they all show the request (the asked one is always among them). */
	editions?: readonly string[];
	/** The title of the book, for the toast. */
	title: string;
	/** What is sent (`bookRequest()` of the fold). */
	wish: NewWish;
	/**
	 * The book that asked is still on screen and says a failure under its button; else the
	 * failure comes as a toast, so that it is not lost after the sheet closed.
	 */
	shown?: () => boolean;
	/** Called with the new request before anything else learns of it (the book that asked). */
	onwish?: (wish: Wish) => void;
	/**
	 * No toast "Angefragt": the place that asked offers "Rückgängig" itself (an offer in the
	 * story "Seit deinem letzten Besuch"). Failures are said as before.
	 */
	quiet?: boolean;
}

export interface KnownRequest {
	/** The edition shown; null for a request without one (a whole series, a book without ASIN). */
	asin: string | null;
	/** Every edition of the book. */
	editions?: readonly string[];
	/** The request. */
	id: number;
	/** The title of the book or the name of the series, for the toast. */
	title: string;
	/** Called with the request after withdrawing it and after "Rückgängig" (a list follows). */
	onchange?: (wish: Wish) => void;
	/** Where the focus goes after "Rückgängig"; without it the light button of the open book. */
	focusAfterUndo?: () => HTMLElement | null;
	/**
	 * The book that asked is still on screen: an undo refused by the server lets it send its cover
	 * to "Meine Hörbücher" again when it closes. Without it, or once it is gone, nothing flies.
	 */
	shown?: () => boolean;
}

/**
 * The light button of the book that is open, where the focus goes after "Rückgängig": the
 * sheet's when a sheet lies over the page of a book (the page is inert then).
 */
function bookCta(): HTMLElement | null {
	if (typeof document === 'undefined') return null;
	const buttons = document.querySelectorAll<HTMLElement>('[data-book-cta]');
	return [...buttons].find((button) => button.closest('[inert]') === null) ?? null;
}

function editionsOf(input: { asin: string | null; editions?: readonly string[] }): string[] {
	return [input.asin, ...(input.editions ?? [])].filter((asin): asin is string => !!asin);
}

/** Quota and the badge on "Meine Hörbücher" follow every change. */
function refreshCounts(): void {
	void refreshBadge();
	void refreshMe();
}

function outcomeOf(problem: Problem): Exclude<RequestOutcome, 'requested'> {
	if (problem.status === null) return 'offline';
	if (problem.limitReached) return 'limit';
	if (problem.libraryItemId !== null) return 'owned';
	if (problem.wishId !== null) return 'exists';
	return 'failed';
}

/** The sentence about the room left after a limit, read from the newest `Me`. */
function limitSentence(): Sentence {
	const text = quotaSentence(me.current?.quota, t, i18n.locale);
	return text ? { text } : { key: 'portal.book.failed' };
}

/**
 * What a book says under its button after "Anfragen" ended this way: how much room is left
 * after a limit, the network sentence offline, "Das hat nicht geklappt …" for anything else.
 * Nothing when it went through, or when the book shows the reason itself once loaded again.
 */
export function outcomeSentence(outcome: RequestOutcome): Sentence | null {
	switch (outcome) {
		case 'limit':
			return limitSentence();
		case 'offline':
			return { key: 'error.network' };
		case 'failed':
			return { key: 'portal.book.failed' };
		default:
			return null;
	}
}

/** The words of a failure that has no place on a book any more, as a toast without undo. */
function sayInToast(sentence: Sentence, title: string): void {
	toast.show({ title: sentenceText(sentence, t), text: title });
}

/** Why an undo, a restore or a withdrawal did not go through: the server's words, if any. */
function refusal(problem: Problem): string {
	if (problem.status === null) return t('error.network');
	return problem.message ?? t('portal.toast.tooLate');
}

// eslint-disable-next-line svelte/prefer-svelte-reactivity -- the requests on their way; `requesting` is what renders
const pending = new Map<string, Promise<RequestResult>>();

/**
 * "Anfragen": ask for the book, undoably. A second tap while the first is on its way gets the
 * same answer.
 */
export function requestBook(input: BookRequest): Promise<RequestResult> {
	const running = pending.get(input.asin);
	if (running) return running;
	const result = send(input).finally(() => {
		pending.delete(input.asin);
		requesting.delete(input.asin);
	});
	pending.set(input.asin, result);
	requesting.add(input.asin);
	return result;
}

async function send(input: BookRequest): Promise<RequestResult> {
	const { asin, title } = input;
	const editions = editionsOf(input);
	try {
		const wish = await createWish(input.wish);
		input.onwish?.(wish);
		rememberWish(editions, { id: wish.id, status: wish.status, mine: true });
		refreshCounts();
		if (!input.quiet) {
			toast.show({
				title: t('portal.toast.requested'),
				text: title,
				undo: () => undoRequest({ asin, editions, id: wish.id, title, shown: input.shown }),
				focusAfterUndo: bookCta
			});
		}
		return { outcome: 'requested', wish };
	} catch (error) {
		const problem = problemOf(error);
		const outcome = outcomeOf(problem);
		// The sentence about the room left needs the newest numbers.
		if (outcome === 'limit') await refreshMe();
		const sentence = outcomeSentence(outcome);
		if (sentence && !(input.shown?.() ?? false)) sayInToast(sentence, title);
		return { outcome, problem };
	}
}

/**
 * "Rückgängig" in the toast after "Anfragen": as if it had never been asked. The cover on its
 * way to "Meine Hörbücher" goes at once, and closing the book sends none (`lib/book/fly.ts`).
 */
export async function undoRequest(input: KnownRequest): Promise<boolean> {
	const { asin } = input;
	if (asin !== null) {
		cancelTabFlight(asin);
		tips.dropLanding(asin);
	}
	const armed = asin !== null && disarmTabFlight(asin);
	try {
		await undoWish(input.id);
	} catch (error) {
		// Too late, or it is being fetched already: it stays, and can still be withdrawn. Its book,
		// still open, sends its cover when it closes; a book closed meanwhile sends none later.
		if (armed && asin !== null && (input.shown?.() ?? false)) armTabFlight(asin);
		toast.show({ title: refusal(problemOf(error)), text: input.title });
		return false;
	}
	rememberWish(editionsOf(input), null);
	refreshCounts();
	return true;
}

/**
 * "Anfrage zurückziehen" on a book and "Zurückziehen" in "Meine Anfragen", at once and without
 * asking: the toast offers "Rückgängig". The problem when it did not go through (the place
 * that asked says it), else null.
 */
export async function withdrawRequest(input: KnownRequest): Promise<Problem | null> {
	let withdrawn: Wish;
	try {
		withdrawn = await cancelWish(input.id);
	} catch (error) {
		return problemOf(error);
	}
	rememberWish(editionsOf(input), null);
	if (input.asin !== null) disarmTabFlight(input.asin);
	withdrawnHere.add(input.id);
	refreshCounts();
	input.onchange?.(withdrawn);
	toast.show({
		title: t('portal.toast.withdrawn'),
		text: input.title,
		undo: () => restoreRequest(input),
		focusAfterUndo: input.focusAfterUndo ?? bookCta
	});
	return null;
}

/** "Rückgängig" in the toast after withdrawing: the request stands where it stood. */
export async function restoreRequest(input: KnownRequest): Promise<boolean> {
	let wish: Wish;
	try {
		wish = await restoreWish(input.id);
	} catch (error) {
		const problem = problemOf(error);
		if (problem.limitReached) {
			// Withdrawing made room that another request took meanwhile.
			await refreshMe();
			sayInToast(limitSentence(), input.title);
		} else {
			toast.show({ title: refusal(problem), text: input.title });
		}
		return false;
	}
	rememberWish(editionsOf(input), { id: wish.id, status: wish.status, mine: true });
	withdrawnHere.delete(input.id);
	refreshCounts();
	input.onchange?.(wish);
	return true;
}

/**
 * A whole series was asked for ("Ganze Serie anfragen" on a book, "Fehlende anfragen" and "Nur
 * die Lücken" on the gaps page): the same toast as for a book, with the name of the series and
 * "Rückgängig", which takes back the volumes and the following the request started, with the
 * bookmarks that came with it. `onundo` runs once that went through: the place that asked
 * loads again, as it did after the request.
 */
export function seriesRequested(input: { wish: Wish; name: string; onundo?: () => void }): void {
	const { wish, name } = input;
	refreshCounts();
	toast.show({
		title: t('portal.toast.requested'),
		text: name,
		undo: async () => {
			try {
				await undoWish(wish.id);
			} catch (error) {
				toast.show({ title: refusal(problemOf(error)), text: name });
				return;
			}
			// "Serie folgen" and "Gemerkt" show what the server keeps now.
			await reloadWatching().catch(() => undefined);
			refreshCounts();
			input.onundo?.();
		},
		focusAfterUndo: bookCta
	});
}
