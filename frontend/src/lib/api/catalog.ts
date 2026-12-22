import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/catalog.py and schemas.py. */

export type Language = 'de' | 'en';
export type EditionKind = 'reading' | 'audio_drama';

export type WishStatus =
	| 'awaiting_approval'
	| 'pending'
	| 'searching'
	| 'not_found'
	| 'downloading'
	| 'importing'
	| 'needs_attention'
	| 'converting'
	| 'fulfilled'
	| 'failed'
	| 'cancelled'
	| 'rejected';

export interface WishRef {
	id: number;
	status: WishStatus;
	/**
	 * The viewer asked for it (or for its series). Filled only where the request app shows
	 * hits (search, discover, book page, gaps); elsewhere, such as the library, upgrades and
	 * the admin book and series pages, it is false. Never says who else asked.
	 */
	mine?: boolean;
	/** A question about it (or its series or a volume) waits for the viewer. Only when `mine`. */
	asks_you?: boolean;
}

export interface AuthorRef {
	id: number;
	name: string;
}

export interface SeriesRef {
	id: number;
	name: string;
	language: Language;
	position: string | null;
	is_primary: boolean;
}

export interface BookSummary {
	id: number;
	title: string;
	subtitle: string | null;
	language: Language;
	authors: AuthorRef[];
	series: SeriesRef[];
	cover_url: string | null;
	/** The edition for the book page of the request app (`/app/books/{asin}`), if one has an ASIN. */
	asin?: string | null;
}

export interface ProviderSeriesRef {
	name: string;
	position: string | null;
	/** Audible series ASIN, used to show the whole series. */
	asin: string | null;
}

/** One edition at Audible, with what AudioARR knows about its book. */
export interface CatalogHit {
	asin: string;
	title: string;
	subtitle: string | null;
	authors: string[];
	narrators: string[];
	series: ProviderSeriesRef[];
	language: Language | null;
	abridged: boolean | null;
	kind: EditionKind | null;
	runtime_minutes: number | null;
	release_date: string | null;
	cover_url: string | null;
	book_id: number | null;
	/** An open wish for the book. */
	wish: WishRef | null;
	/** The book is in the library. */
	owned: boolean;
	/**
	 * In the library, but the own account in Audiobookshelf does not show it: AudioARR limits it
	 * to the own books and this one is not the person's yet. `unlockBook` changes that.
	 */
	locked?: boolean;
	/** The book in Audiobookshelf, if it is there; `null` while `locked`. */
	library_url?: string | null;
	/** `audiobookshelf` when Audible did not answer and the search of Audiobookshelf did. */
	source: string;
}

export interface SeriesPreview {
	asin: string;
	name: string;
	language: Language | null;
	series_id: number | null;
	wish: WishRef | null;
	/** In reading order. */
	volumes: CatalogHit[];
	/** Volumes a series wish would ask for. */
	missing: number;
}

export function searchCatalog(query: string, language: Language | null): Promise<CatalogHit[]> {
	const params = new URLSearchParams({ q: query });
	if (language) params.set('language', language);
	return apiRequest<CatalogHit[]>(`/catalog/search?${params}`);
}

/** "Meintest du …?" for a search without hits: a known title, author or series close to the
 *  query, from the names in the catalog; `null` when there is nothing to suggest. */
export async function suggestSearch(query: string): Promise<string | null> {
	const params = new URLSearchParams({ q: query });
	const { suggestion } = await apiRequest<{ suggestion: string | null }>(
		`/catalog/suggest?${params}`
	);
	return suggestion;
}

/** A series found through the books of a search. */
export interface SeriesHit {
	asin: string;
	name: string;
	language: Language | null;
	authors: string[];
	/** Cover of the lowest volume among the hits. */
	cover_url: string | null;
	/** Books of this series among the hits. */
	matches: number;
	/** Volumes Audible lists, if it could be asked. */
	volumes: number | null;
	/** The series in the catalog, if known. */
	series_id: number | null;
	/** An open wish for the whole series. */
	wish: WishRef | null;
}

export function searchSeries(query: string, language: Language | null): Promise<SeriesHit[]> {
	const params = new URLSearchParams({ q: query });
	if (language) params.set('language', language);
	return apiRequest<SeriesHit[]>(`/catalog/series-search?${params}`);
}

export function getSeriesPreview(asin: string, language: Language | null): Promise<SeriesPreview> {
	const params = new URLSearchParams();
	if (language) params.set('language', language);
	const query = params.size > 0 ? `?${params}` : '';
	return apiRequest<SeriesPreview>(`/catalog/series/${encodeURIComponent(asin)}${query}`);
}
