import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/watchlist.py (AP-182). */

export type WatchState = 'upcoming' | 'released' | 'requested' | 'owned';

export interface WatchedBook {
	id: number;
	title: string;
	authors: string[];
	language: string;
	release_date: string | null;
	/** An edition to link to. */
	asin: string | null;
	cover_url: string | null;
	series: string | null;
	position: string | null;
}

export interface WatchlistItem {
	id: number;
	book: WatchedBook;
	/**
	 * `upcoming`: comes out later (requested then, with `request_on_release`); `released`: out,
	 * request it yourself.
	 */
	state: WatchState;
	/** The release day asks for the book. `false`: only kept in mind ("Für später merken"). */
	request_on_release: boolean;
	/** The open wish for the book. */
	wish_id: number | null;
	/** Put there because of a followed series. */
	from_series: string | null;
	added_at: string;
	outcome: 'requested' | 'wished' | 'owned' | 'not_allowed' | null;
}

export interface SeriesFollow {
	id: number;
	series_id: number;
	asin: string | null;
	name: string;
	language: string;
	followed_at: string;
}

export interface WatchKeys {
	/** Edition ASIN → watchlist item. */
	items: Record<string, number>;
	/** Series ASIN → follow. */
	series: Record<string, number>;
}

export function listWatchlist(): Promise<WatchlistItem[]> {
	return apiRequest<WatchlistItem[]>('/watchlist');
}

export function getWatchKeys(): Promise<WatchKeys> {
	return apiRequest<WatchKeys>('/watchlist/keys');
}

/** `requestOnRelease: false`: only keep it in mind, the release day asks for nothing. */
export function watchBook(asin: string, requestOnRelease = true): Promise<WatchlistItem> {
	// The backend asks for the book on its release day unless told otherwise.
	const json = requestOnRelease
		? { edition_asin: asin }
		: { edition_asin: asin, request_on_release: false };
	return apiRequest<WatchlistItem>('/watchlist', { method: 'POST', json });
}

export function unwatchBook(itemId: number): Promise<void> {
	return apiRequest<void>(`/watchlist/${itemId}`, { method: 'DELETE' });
}

export function listFollows(): Promise<SeriesFollow[]> {
	return apiRequest<SeriesFollow[]>('/watchlist/series');
}

export function followSeries(asin: string): Promise<SeriesFollow> {
	return apiRequest<SeriesFollow>('/watchlist/series', {
		method: 'POST',
		json: { series_asin: asin }
	});
}

export function unfollowSeries(followId: number): Promise<void> {
	return apiRequest<void>(`/watchlist/series/${followId}`, { method: 'DELETE' });
}
