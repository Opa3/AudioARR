import type { Language } from './catalog';
import { apiRequest } from './client';
import type { LinkResult } from './inventory';

/** Shapes follow backend/src/audioarr/api/v1/own_books.py. */

/** A book in a book database other than Audible. */
export interface BookHit {
	source: 'dnb' | 'hardcover';
	title: string;
	subtitle: string | null;
	authors: string[];
	series: string | null;
	position: string | null;
	language: Language | null;
	year: number | null;
	isbn: string | null;
	publisher: string | null;
	cover_url: string | null;
}

export interface OtherSources {
	hits: BookHit[];
	/** Why a database did not answer. */
	problems: string[];
}

/** The book of a folder that Audible does not list. */
export interface OwnBookData {
	title: string;
	authors: string[];
	language: Language;
	series: string | null;
	position: string | null;
	isbn: string | null;
	publisher: string | null;
	cover_url: string | null;
	source: BookHit['source'] | null;
}

export interface OwnBookResult extends LinkResult {
	title: string;
	/** `false`: the catalog had this book already. */
	created: boolean;
}

/** Books matching `query` in the other book databases. */
export function searchOtherSources(
	query: string,
	language: Language | null
): Promise<OtherSources> {
	const params = new URLSearchParams({ query });
	if (language) params.set('language', language);
	return apiRequest<OtherSources>(`/inventory/other-sources?${params}`);
}

/** Create the book of a folder without a book and link the two. */
export function createOwnBook(itemId: number, book: OwnBookData): Promise<OwnBookResult> {
	return apiRequest<OwnBookResult>(`/inventory/items/${itemId}/own-book`, {
		method: 'POST',
		json: book
	});
}
