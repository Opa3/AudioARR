import type { BookSummary, Language, WishRef, WishStatus } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/library.py and catalog.py (series detail). */

export type BookState = 'owned' | 'wished' | 'missing';

/** Order of the books: titles and authors from A to Z, days with the newest first. */
export type BookSort = 'title' | 'added' | 'author' | 'released';

export interface LibraryBook extends BookSummary {
	state: BookState;
	/** The open wish for the book. */
	wish: WishRef | null;
	library_item_id: number | null;
	/** Owned, without an open wish, and below its quality profile: a better release could
	 * replace it. */
	upgradable?: boolean;
	/** The book in Audiobookshelf under its public address, once it is there. */
	library_url?: string | null;
	/** When the newest folder of the book came into the library. */
	added_at?: string | null;
	release_date?: string | null;
}

export interface Counts {
	books: number;
	owned: number;
	wished: number;
	missing: number;
}

export interface AuthorSummary extends Counts {
	id: number;
	name: string;
	image_url: string | null;
	/** New books of the author are wished on their own. */
	monitored: boolean;
	series: number;
	/** When the newest book of the author came into the library. */
	added_at: string | null;
}

/** Monitoring of a series or an author (backend/src/audioarr/api/v1/monitoring.py). */
export interface Monitoring {
	monitored: boolean;
	/** New books are those released on or after this day. */
	since: string | null;
	language: Language;
	/** null: the default profile. */
	quality_profile_id: number | null;
	/** When Audible was last asked. */
	checked_at: string | null;
}

export interface MonitoringChange {
	monitored: boolean;
	quality_profile_id: number | null;
	/** Authors only: the language of the books to watch. */
	language?: Language;
}

export interface SeriesSummary extends Counts {
	id: number;
	name: string;
	language: Language;
	monitored: boolean;
	wish: WishRef | null;
	/** Volumes a series wish would ask for. */
	gaps: number;
}

export interface AuthorDetail extends AuthorSummary {
	description: string | null;
	/** null: monitoring was never switched on. */
	monitoring: Monitoring | null;
	series_list: SeriesSummary[];
	standalone: LibraryBook[];
	/** The author in Audiobookshelf, once a scan saw one of their books there. */
	library_url?: string | null;
}

export interface SeriesVolume {
	position: string | null;
	/** Set by hand: fetching the series from Audible keeps it. */
	position_locked: boolean;
	book: BookSummary;
	owned: boolean;
	wish: WishRef | null;
	upgradable: boolean;
	/** The book in Audiobookshelf. */
	library_url?: string | null;
}

export interface SeriesDetail {
	id: number;
	name: string;
	language: Language;
	author_id: number;
	audible_id: string | null;
	monitored: boolean;
	monitoring: Monitoring;
	wish: WishRef | null;
	/** In reading order. */
	volumes: SeriesVolume[];
	/** The series in Audiobookshelf, once a scan saw it there. */
	library_url?: string | null;
}

export interface BookFilter {
	state?: BookState;
	q?: string;
	language?: Language;
	/** By title when left out. */
	sort?: BookSort;
	limit?: number;
	offset?: number;
}

export function listAuthors(q?: string): Promise<AuthorSummary[]> {
	const params = new URLSearchParams();
	if (q) params.set('q', q);
	const query = params.size > 0 ? `?${params}` : '';
	return apiRequest<AuthorSummary[]>(`/library/authors${query}`);
}

export function getAuthor(id: number): Promise<AuthorDetail> {
	return apiRequest<AuthorDetail>(`/library/authors/${id}`);
}

export function listBooks(filter: BookFilter = {}): Promise<LibraryBook[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.offset) params.set('offset', String(filter.offset));
	if (filter.state) params.set('state', filter.state);
	if (filter.q) params.set('q', filter.q);
	if (filter.language) params.set('language', filter.language);
	if (filter.sort) params.set('sort', filter.sort);
	return apiRequest<LibraryBook[]>(`/library/books?${params}`);
}

export function getSeries(id: number): Promise<SeriesDetail> {
	return apiRequest<SeriesDetail>(`/series/${id}`);
}

export function setMonitoring(
	target: 'series' | 'authors',
	id: number,
	change: MonitoringChange
): Promise<Monitoring> {
	return apiRequest<Monitoring>(`/${target}/${id}/monitoring`, { method: 'PUT', json: change });
}

/** A volume of a series as a library book. */
export function volumeBook(volume: SeriesVolume): LibraryBook {
	return {
		...volume.book,
		state: volume.owned ? 'owned' : volume.wish ? 'wished' : 'missing',
		wish: volume.wish,
		library_item_id: null,
		upgradable: volume.upgradable,
		library_url: volume.library_url ?? null
	};
}

/** A book released lately or announced (GET /library/calendar). */
export interface CalendarEntry extends LibraryBook {
	release_date: string;
	/** A monitored series or author covers it: it is wished on its release day. */
	monitored: boolean;
}

/** A book wish still waiting for a release (GET /library/wanted). */
export interface WantedEntry {
	wish_id: number;
	status: WishStatus;
	status_message: string | null;
	book: BookSummary;
	release_date: string | null;
	/** Announced: the regular search waits for the release day. */
	waiting_for_release: boolean;
	last_searched_at: string | null;
	/** null: soon, or on the release day. */
	next_search_at: string | null;
}

export function getCalendar(daysBack = 30, daysAhead = 365): Promise<CalendarEntry[]> {
	const params = new URLSearchParams({
		days_back: String(daysBack),
		days_ahead: String(daysAhead)
	});
	return apiRequest<CalendarEntry[]>(`/library/calendar?${params}`);
}

export function getWanted(): Promise<WantedEntry[]> {
	return apiRequest<WantedEntry[]>('/library/wanted');
}

/** Corrections by hand (backend/src/audioarr/api/v1/catalog_edit.py). null empties a field. */
export interface BookChanges {
	title?: string;
	subtitle?: string | null;
	description?: string | null;
	release_date?: string | null;
}

export function changeBook(id: number, changes: BookChanges): Promise<unknown> {
	return apiRequest<unknown>(`/books/${id}`, { method: 'PATCH', json: changes });
}

export interface PositionChange {
	/** Left out: the number stays. null: no number. */
	position?: string | null;
	/** false: the next fetch from Audible decides the number again. */
	locked: boolean;
}

/** Set the volume number of a book in a series; a number set here is kept against Audible. */
export function changePosition(
	seriesId: number,
	bookId: number,
	change: PositionChange
): Promise<SeriesDetail> {
	return apiRequest<SeriesDetail>(`/series/${seriesId}/books/${bookId}`, {
		method: 'PATCH',
		json: change
	});
}
