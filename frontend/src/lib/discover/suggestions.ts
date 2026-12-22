import { suggestSearch } from '#lib/api/catalog.ts';
import { SEARCH_MIN } from './search.ts';

/*
 * "Meintest du „…“?" for a search on Entdecken without hits (prototype-spec §4.2,
 * docs/entdecken.md#suche-auf-entdecken): the catalog names a known title, author or series
 * close to the query (`GET /catalog/suggest`). Each query is asked for once while the tab lives;
 * a failure suggests nothing and is asked for again only when that search shows again.
 */

/** How many queries keep their answer; the oldest goes first. */
const KEPT = 50;

export interface Suggestions {
	/** The suggestion for `query`, or null for none; never fails (a failure is null too). */
	ask(query: string): Promise<string | null>;
}

export function createSuggestions(
	source: (query: string) => Promise<string | null> = suggestSearch,
	kept: number = KEPT
): Suggestions {
	const asked = new Map<string, Promise<string | null>>();
	return {
		ask(query) {
			const known = asked.get(query);
			if (known) return known;
			const answer: Promise<string | null> = source(query).then(
				(title) => title,
				() => {
					// Asked again the next time this search shows.
					if (asked.get(query) === answer) asked.delete(query);
					return null;
				}
			);
			asked.set(query, answer);
			if (asked.size > kept) asked.delete(asked.keys().next().value as string);
			return answer;
		}
	};
}

/** The suggestions of the request app, one store for the tab. */
export const suggestions: Suggestions = createSuggestions();

/** What the catalog answered, and for which query. */
export interface Suggested {
	query: string;
	title: string | null;
}

/**
 * The suggestion as the button offers it on the search for `query`, trimmed; null where there is
 * none, where the answer belongs to another (older) search, where it would not be a search of its
 * own (under two characters), or where it is the query again.
 */
export function offeredSuggestion(query: string, answer: Suggested | null): string | null {
	if (answer === null || answer.query !== query) return null;
	const title = answer.title?.trim() ?? '';
	if (title.length < SEARCH_MIN) return null;
	return title.toLocaleLowerCase() === query.trim().toLocaleLowerCase() ? null : title;
}

/** How far the search for a taken suggestion got, as the page shows it. */
export interface SuggestionSearch {
	/** The query in the address. */
	query: string;
	/** The query of the results on the page; null before any. */
	shown: string | null;
	/** The results on the page belong to the query in the address. */
	settled: boolean;
	/** The search failed: "Noch einmal versuchen" stands there. */
	failed: boolean;
}

/**
 * Where the focus goes after "Meintest du „{taken}“?": to the heading of what the search for it
 * found, to "Noch einmal versuchen" when it failed, or nowhere yet (null) while it is on its way
 * or the address does not hold it (yet).
 */
export function focusAfterSuggestion(
	taken: string,
	search: SuggestionSearch
): 'heading' | 'retry' | null {
	if (search.query !== taken) return null;
	if (search.settled) return search.shown === taken ? 'heading' : null;
	return search.failed ? 'retry' : null;
}
