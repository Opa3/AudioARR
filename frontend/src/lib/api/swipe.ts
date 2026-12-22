import type { AiTask, LibraryCheckAdvice } from './ai';
import { apiRequest } from './client';
import type { MoveStep, Run } from './moves';
import type { ReviewItem } from './review';

/** Shapes follow backend/src/audioarr/api/v1/library_swipe.py. */

/** How far the language model is with one folder. */
export type CheckState = 'ready' | 'failed' | 'running' | 'none';

export type SwipeDecision = 'approve' | 'keep' | 'reset';

export interface SwipeStatus {
	/** Cards nobody decided on. */
	waiting: number;
	/** Of these, the ones the language model is through with (all, without a provider). */
	ready: number;
	/** Of these, the ones whose check is queued or running. */
	checking: number;
	/** Approved moves that wait for the run. */
	approved: number;
	ai_configured: boolean;
	/** Why no folder is checked right now (a limit of the AI settings), in German. */
	ai_limit: string | null;
}

export interface SwipeCard {
	item: ReviewItem;
	cover_url: string | null;
	/** The book the check took the folder for, at Audible; a search when it has no ASIN. */
	audible_url: string | null;
	/** The dry run of this move alone. */
	step: MoveStep;
	/** `null`: no provider is set up, nothing is checked. */
	ai_state: CheckState | null;
	check: AiTask<LibraryCheckAdvice> | null;
}

export interface SwipeDeck {
	status: SwipeStatus;
	cards: SwipeCard[];
}

export interface SwipeAnswer {
	/** `false`: the book cannot be moved now, see `step`; nothing was approved. */
	accepted: boolean;
	step: MoveStep | null;
	status: SwipeStatus;
}

export interface SwipeRun {
	/** `null`: none of the approved books could be moved. */
	run: Run | null;
	/** Approved books that were left out, with the reason. They are cards again. */
	refused: MoveStep[];
	status: SwipeStatus;
}

export interface DeckFilter {
	limit?: number;
	/** Cards put aside for later. */
	exclude?: number[];
	/** Also cards the language model has not checked (yet). */
	unchecked?: boolean;
}

export function deckParams(filter: DeckFilter): URLSearchParams {
	const params = new URLSearchParams();
	if (filter.limit !== undefined) params.set('limit', String(filter.limit));
	for (const id of filter.exclude ?? []) params.append('exclude', String(id));
	if (filter.unchecked) params.set('unchecked', 'true');
	return params;
}

/** The next cards, by path. Changes nothing. */
export function dealCards(filter: DeckFilter = {}): Promise<SwipeDeck> {
	const params = deckParams(filter);
	const query = params.size > 0 ? `?${params}` : '';
	return apiRequest<SwipeDeck>(`/library/swipe${query}`);
}

export function getSwipeStatus(): Promise<SwipeStatus> {
	return apiRequest<SwipeStatus>('/library/swipe/status');
}

/** Let the language model check the cards in the background, the next ones first. */
export function prepareDeck(): Promise<SwipeStatus> {
	return apiRequest<SwipeStatus>('/library/swipe/prepare', { method: 'POST' });
}

/** Approve the move, leave the book as it is, or take either back. Moves nothing. */
export function decideCard(itemId: number, decision: SwipeDecision): Promise<SwipeAnswer> {
	return apiRequest<SwipeAnswer>(`/library/swipe/${itemId}`, {
		method: 'POST',
		json: { decision }
	});
}

/** The approved moves that wait for the run. */
export function listApproved(): Promise<ReviewItem[]> {
	return apiRequest<ReviewItem[]>('/library/swipe/approved');
}

/** Move every approved book, as one run. The server plans again first. */
export function moveApproved(): Promise<SwipeRun> {
	return apiRequest<SwipeRun>('/library/swipe/move', { method: 'POST' });
}
