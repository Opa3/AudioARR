import type { BookSummary, SeriesRef, WishRef } from './catalog';
import { apiRequest } from './client';
import type { Question } from './questions';
import type { RequestProgress } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/recap.py ("Seit deinem letzten Besuch"). */

/**
 * In this order in `items`: `ready` (a book arrived), `question` (waits for the person),
 * `progress` (approved, loading, importing), `not_found` (nothing found yet, still looking),
 * `offer` (a new volume of a series the person requested from).
 */
export type RecapKind = 'ready' | 'question' | 'progress' | 'not_found' | 'offer';

export interface RecapOffer {
	series: SeriesRef;
	position: string | null;
	/** What the person requested from the series, a book title or the series name. */
	requested: string;
}

export interface RecapItem {
	/** Stable while the item means the same thing: for "seen" in the app. */
	key: string;
	kind: RecapKind;
	/** The newest event behind the item; for a question when it was asked, for an offer the release day. */
	occurred_at: string;
	/** Book title or series name. */
	title: string;
	/** The request; `null` for an offer. `mine` false: a request of someone else the person follows. */
	wish: WishRef | null;
	/** The book to show: the volume that arrived or moved, the book offered. */
	book: BookSummary | null;
	/** For a series request and for an offer. */
	series: SeriesRef | null;
	progress: RequestProgress | null;
	/** 1 Du fragst an, 2 Ein Admin gibt frei, 3 AudioARR besorgt es, 4 Du hörst es. */
	step: number | null;
	question: Question | null;
	offer: RecapOffer | null;
}

export interface Recap {
	/** The last visit (at most 30 days back). */
	since: string;
	/** Now; give it to `markRecapSeen` once the person saw the items. */
	until: string;
	/** At most 20, one per request. Empty: nothing new, no circles. */
	items: RecapItem[];
}

export function getRecap(): Promise<Recap> {
	return apiRequest<Recap>('/me/recap');
}

/** The next recap starts at `until`. Open questions come back until they are answered. */
export function markRecapSeen(until: string): Promise<void> {
	return apiRequest<void>('/me/recap/seen', { method: 'POST', json: { until } });
}

/** "Nein, danke" to a new volume; the AI row does not suggest it either. */
export function dismissRecapOffer(bookId: number): Promise<void> {
	return apiRequest<void>(`/me/recap/offers/${bookId}/dismiss`, { method: 'POST' });
}
