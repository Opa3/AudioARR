import type { LibraryCandidate, LibraryVerdict } from '#lib/api/ai.ts';
import type { SwipeCard } from '#lib/api/swipe.ts';

/** Logic of the swipe page that needs no DOM: what a drag means, which key does what, how
 * cards from the server join the ones on screen. */

export type SwipeDirection = 'left' | 'right';
/** `approve` is a swipe to the right, `keep` one to the left. */
export type SwipeAction = 'approve' | 'keep' | 'later' | 'undo';

/** A drag counts from a third of the card, on wide cards from this many pixels. */
export const SWIPE_DISTANCE = 140;
/** A quick flick counts from this speed (pixels per millisecond) ... */
export const FLICK_SPEED = 0.6;
/** ... once it went this far. */
export const FLICK_DISTANCE = 40;
const MAX_TILT = 12;

/** Where a drag that just ended sends the card; `null` lets it snap back.
 * `velocity`: horizontal speed at the end, in pixels per millisecond. */
export function dragOutcome(
	dx: number,
	dy: number,
	width: number,
	velocity = 0
): SwipeDirection | null {
	const far = Math.abs(dx);
	// Mostly up or down is scrolling that slipped, not a decision.
	if (far <= Math.abs(dy)) return null;
	const needed = Math.min(SWIPE_DISTANCE, width / 3);
	const flicked =
		Math.abs(velocity) >= FLICK_SPEED &&
		far >= FLICK_DISTANCE &&
		Math.sign(velocity) === Math.sign(dx);
	if (far < needed && !flicked) return null;
	return dx > 0 ? 'right' : 'left';
}

/** How far the card leans while it is dragged, in degrees. */
export function dragTilt(dx: number, width: number): number {
	if (width <= 0) return 0;
	return Math.max(-MAX_TILT, Math.min(MAX_TILT, (dx / width) * 2 * MAX_TILT));
}

/** 0 to 1: how close the drag is to counting, for the stamp on the card. */
export function dragProgress(dx: number, width: number): number {
	const needed = Math.min(SWIPE_DISTANCE, width / 3);
	return needed <= 0 ? 0 : Math.min(1, Math.abs(dx) / needed);
}

export function actionOf(direction: SwipeDirection): SwipeAction {
	return direction === 'right' ? 'approve' : 'keep';
}

interface KeyLike {
	key: string;
	altKey?: boolean;
	ctrlKey?: boolean;
	metaKey?: boolean;
	target?: unknown;
}

function typing(target: unknown): boolean {
	if (!target || typeof target !== 'object') return false;
	const element = target as { tagName?: string; isContentEditable?: boolean };
	const tag = (element.tagName ?? '').toUpperCase();
	return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!element.isContentEditable;
}

/** The arrow keys decide: right approves, left keeps. S puts the card aside, Backspace (or Z)
 * takes the last decision back. Up and down stay with the browser, for scrolling a long card.
 * Nothing while typing or with Alt, Ctrl or Cmd held. */
export function keyAction(event: KeyLike): SwipeAction | null {
	if (event.altKey || event.ctrlKey || event.metaKey || typing(event.target)) return null;
	switch (event.key) {
		case 'ArrowRight':
			return 'approve';
		case 'ArrowLeft':
			return 'keep';
		case 's':
		case 'S':
			return 'later';
		case 'Backspace':
		case 'z':
		case 'Z':
			return 'undo';
		default:
			return null;
	}
}

/** The cards on screen after the server dealt again. The card on top stays on top (a person
 * is looking at it), refreshed if the server sent it; behind it come the fresh cards in the
 * server's order. `gone`: decided or put aside here, perhaps still in an answer on its way. */
export function mergeDeck(
	onScreen: SwipeCard[],
	fresh: SwipeCard[],
	gone: ReadonlySet<number>
): SwipeCard[] {
	const id = (card: SwipeCard): number => card.item.library_item_id;
	const dealt = fresh.filter((card) => !gone.has(id(card)));
	const top = onScreen.find((card) => !gone.has(id(card)));
	if (!top) return dealt;
	const again = dealt.find((card) => id(card) === id(top));
	return [again ?? top, ...dealt.filter((card) => id(card) !== id(top))];
}

/** The verdict of the language model, once its check is through and fits the folder. */
export function verdictOf(card: SwipeCard): LibraryVerdict | null {
	if (card.ai_state !== 'ready' || !card.check?.ok || !card.check.value) return null;
	return card.check.value.verdict;
}

/** The model takes the folder for another book than the one the target was built from: a
 * swipe to the right has to be repeated, so a slip does not move the book.
 *
 * That is a linked entry the model calls wrong. And a folder without a link whose
 * metadata.json (the target comes from it then) names another book than the one the model
 * found: another ASIN, or without one a folder name that says something else. */
export function needsSecondLook(card: SwipeCard): boolean {
	const verdict = verdictOf(card);
	if (verdict === 'wrong') return true;
	if (verdict !== 'identified') return false;
	const suggestion = suggestedBook(card);
	if (!suggestion) return false;
	const asin = card.item.identity?.asin;
	if (asin) return asin.toUpperCase() !== suggestion.asin.toUpperCase();
	return card.item.findings.some((finding) => finding.code === 'folder_other_book');
}

/** Whether the card may call its move sure: the check found nothing against it, and the
 * model does not take the folder for another book. */
export function sureMove(card: SwipeCard): boolean {
	return card.item.sure && !needsSecondLook(card);
}

/** The other book the model suggests for the folder, if it named one. */
export function suggestedBook(card: SwipeCard): LibraryCandidate | null {
	const advice = card.ai_state === 'ready' && card.check?.ok ? card.check.value : null;
	if (!advice?.best_asin) return null;
	return advice.candidates.find((candidate) => candidate.asin === advice.best_asin) ?? null;
}

/** Whether the page still waits for the model before it can deal more cards. */
export function waitsForChecks(status: {
	waiting: number;
	ready: number;
	ai_configured: boolean;
	ai_limit: string | null;
}): boolean {
	return status.ai_configured && status.ai_limit === null && status.ready < status.waiting;
}
