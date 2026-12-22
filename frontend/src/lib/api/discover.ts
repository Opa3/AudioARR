import type { CatalogHit, Language } from './catalog';
import { API_BASE, apiRequest } from './client';
import type { RequestProgress, Wish } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/discover.py (docs/entdecken.md). */

export type DiscoverRowKey =
	| 'continue_listening'
	| 'new_releases'
	| 'continue_series'
	| 'because_requested'
	| 'popular'
	| 'new_in_series'
	| 'favorite_narrators'
	| 'more_by_author'
	| 'more_with_narrator'
	| 'recent_requests'
	| 'recently_added'
	| 'upcoming'
	| 'ai_recommendations';

/** Every row the backend knows, in the default order. */
export const allRows: readonly DiscoverRowKey[] = [
	'continue_listening',
	'new_releases',
	'continue_series',
	'because_requested',
	'popular',
	'new_in_series',
	'favorite_narrators',
	'more_by_author',
	'more_with_narrator',
	'recent_requests',
	'recently_added',
	'upcoming',
	'ai_recommendations'
];

/** How far the person got with a book in Audiobookshelf (row `continue_listening`). */
export interface ListeningState {
	/** 0 to 1. */
	progress: number;
	finished: boolean;
	/** Listening time to the end; `null` for a finished book or one of unknown length. */
	seconds_left: number | null;
	/** The last progress. */
	at: string | null;
}

/** A search hit with where the open request for its book stands (AP-190). */
export interface DiscoverHit extends CatalogHit {
	progress?: RequestProgress | null;
	/** Why the language model suggests it (row `ai_recommendations`, UP-27). */
	reason?: string | null;
	/** Only in the row `continue_listening`. */
	listening?: ListeningState | null;
	/** The volume after this one in its series (row `continue_listening`). */
	next_volume?: DiscoverHit | null;
}

/** How the suggestions of the language model stand (row `ai_recommendations`, UP-27). */
export interface AiRowState {
	/** New suggestions are being made: ask for the row again in a few seconds. */
	pending: boolean;
	/** When the shown suggestions were made; `null` before the first run. */
	made_at: string | null;
	/** Why the last run brought nothing new; the shown suggestions are the older ones. */
	error: string | null;
	/** Runs the person may still start in the next 24 hours. */
	runs_left: number;
	model: string | null;
}

export interface DiscoverRow {
	key: DiscoverRowKey;
}

export interface DiscoverRowItems {
	key: DiscoverRowKey;
	language: Language;
	items: DiscoverHit[];
	/** Whom or what a row of own requests follows from (AP-175): author, narrator or title. */
	subject?: string | null;
	/** Only for `ai_recommendations`. */
	ai?: AiRowState | null;
}

/** Why a book is in the caller's release calendar, the most personal first. */
export type CalendarReason =
	'requested' | 'watchlist' | 'series' | 'author' | 'narrator' | 'bestseller';

/** A book of the release calendar (docs/entdecken.md#kalender). */
export interface CalendarHit extends DiscoverHit {
	/** The day AudioARR acts on: the search of a request for it starts then. */
	release_date: string;
	reasons: CalendarReason[];
	/** A monitored series or author covers it: AudioARR wishes it on the release day. */
	monitored: boolean;
	/** With the reason `narrator`: the favourite narrator who reads it. */
	narrator: string | null;
}

export interface ReleaseCalendar {
	language: Language;
	/** The day the calendar starts with, as AudioARR counts it (UTC), YYYY-MM-DD. */
	today: string;
	/** By release day, then title. */
	items: CalendarHit[];
	/** The metadata provider did not answer: favourite narrators and best sellers are missing. */
	incomplete: boolean;
}

export interface BookPage {
	book: DiscoverHit;
	description: string | null;
	publisher: string | null;
	/** Every production of the book in its language, this one first. */
	editions: DiscoverHit[];
	/** ASINs among `editions` that have a sample to listen to (`sampleHref`). */
	samples?: string[];
	similar: DiscoverHit[];
	/** The language a wish for this book falls back to by the settings, `null` for none. */
	fallback_language?: Language | null;
}

export interface AuthorSeries {
	asin: string | null;
	name: string;
	/** In reading order. */
	books: DiscoverHit[];
}

export interface AuthorPage {
	name: string;
	language: Language;
	series: AuthorSeries[];
	standalone: DiscoverHit[];
	/** `false`: Audible lists more under the name than AudioARR reads; older books can be missing. */
	complete: boolean;
}

export interface NarratorPage {
	name: string;
	language: Language;
	/** The caller follows this narrator. */
	favorite: boolean;
	books: DiscoverHit[];
}

export interface Person {
	name: string;
	/** Books of theirs among what Audible lists for the name. */
	books: number;
	cover_url: string | null;
	/** `books` is every book of theirs in the language, as their page lists them. */
	complete: boolean;
}

function query(params: Record<string, string | null | undefined>): string {
	const search = new URLSearchParams();
	for (const [key, value] of Object.entries(params)) if (value) search.set(key, value);
	return search.size > 0 ? `?${search}` : '';
}

export function listRows(): Promise<DiscoverRow[]> {
	return apiRequest<DiscoverRow[]>('/discover/rows');
}

export function getRow(
	key: DiscoverRowKey,
	language: Language | null,
	limit = 20
): Promise<DiscoverRowItems> {
	return apiRequest<DiscoverRowItems>(
		`/discover/rows/${key}${query({ language, limit: String(limit) })}`
	);
}

export function getReleaseCalendar(language: Language | null): Promise<ReleaseCalendar> {
	return apiRequest<ReleaseCalendar>(`/discover/calendar${query({ language })}`);
}

export function getBookPage(asin: string, language: Language | null = null): Promise<BookPage> {
	return apiRequest<BookPage>(`/discover/books/${encodeURIComponent(asin)}${query({ language })}`);
}

/**
 * Where an audio element gets the sample of an edition: AudioARR fetches it at Audible and
 * passes it on, so the browser only talks to AudioARR.
 */
export function sampleHref(asin: string): string {
	return `${API_BASE}/discover/books/${encodeURIComponent(asin)}/sample`;
}

export function getAuthorPage(name: string, language: Language | null): Promise<AuthorPage> {
	return apiRequest<AuthorPage>(`/discover/author${query({ name, language })}`);
}

export function getNarratorPage(name: string, language: Language | null): Promise<NarratorPage> {
	return apiRequest<NarratorPage>(`/discover/narrator${query({ name, language })}`);
}

export function searchPeople(
	q: string,
	kind: 'author' | 'narrator',
	language: Language | null
): Promise<Person[]> {
	return apiRequest<Person[]>(`/discover/people${query({ q, kind, language })}`);
}

export function listFavoriteNarrators(): Promise<string[]> {
	return apiRequest<string[]>('/discover/favorite-narrators');
}

export function followNarrator(name: string): Promise<string[]> {
	return apiRequest<string[]>('/discover/favorite-narrators', { method: 'POST', json: { name } });
}

export function unfollowNarrator(name: string): Promise<void> {
	return apiRequest<void>(`/discover/favorite-narrators${query({ name })}`, { method: 'DELETE' });
}

/** Ask the language model for new suggestions now ("Neue Vorschläge", UP-27). */
export function renewAiRecommendations(language: Language | null): Promise<AiRowState> {
	return apiRequest<AiRowState>(`/discover/ai-recommendations${query({ language })}`, {
		method: 'POST'
	});
}

/** Not interested: the suggestion is hidden and the model is told not to suggest it again. */
export function dismissAiRecommendation(asin: string): Promise<void> {
	return apiRequest<void>('/discover/ai-recommendations/dismissed', {
		method: 'POST',
		json: { asin }
	});
}

export function undoDismissAiRecommendation(asin: string): Promise<void> {
	return apiRequest<void>(`/discover/ai-recommendations/dismissed/${encodeURIComponent(asin)}`, {
		method: 'DELETE'
	});
}

/** Admins: which rows the page shows, in which order (settings section `discover`). */
export function getRowSettings(): Promise<{ rows: DiscoverRowKey[] }> {
	return apiRequest<{ rows: DiscoverRowKey[] }>('/settings/discover');
}

export function saveRowSettings(rows: DiscoverRowKey[]): Promise<{ rows: DiscoverRowKey[] }> {
	return apiRequest<{ rows: DiscoverRowKey[] }>('/settings/discover', {
		method: 'PATCH',
		json: { rows }
	});
}

/**
 * Wish a whole series, leaving out the volumes someone deselected (their ASINs). With `follow`
 * the person also follows the series: volumes that come out later are requested in their name.
 * `undoable`: the request app offers "Rückgängig" for a moment (`undoWish`), which takes back
 * the volumes and the following too.
 */
export function requestSeries(
	seriesAsin: string,
	skipAsins: string[],
	follow = false,
	undoable = false
): Promise<Wish> {
	const json = { series_asin: seriesAsin, skip_asins: skipAsins, follow };
	return apiRequest<Wish>('/wishes', {
		method: 'POST',
		json: undoable ? { ...json, undoable: true } : json
	});
}
