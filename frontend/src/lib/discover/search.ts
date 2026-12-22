import { resolve } from '$app/paths';
import type { ResolvedPathname } from '$app/types';
import type { Language } from '#lib/api/catalog.ts';

/*
 * The search on Entdecken (prototype-spec §4.2, §14.1; docs/entdecken.md): what is typed lives
 * in the address (`/app?q=…`), so that a reload keeps it and Back closes it. The search pushes
 * one entry into the history when it starts, later keystrokes replace it, and under two
 * characters it goes away again: back, if the search pushed it, else replaced by the address
 * without the query (reloaded, or come from a link).
 */

/** Results from this many characters on, trimmed. */
export const SEARCH_MIN = 2;
/** Typing waits this long before it searches. */
export const SEARCH_DEBOUNCE_MS = 250;
/** Screen readers hear "{n} Treffer" or "Nichts gefunden" this long after the results settle. */
export const SEARCH_ANNOUNCE_MS = 500;

/** An address to read, `page.url` among them (whose parameters cannot be changed). */
type Address = {
	readonly searchParams: Omit<URLSearchParams, 'set' | 'append' | 'delete' | 'sort'>;
};

/** What the address holds as typed (`?q=`), untrimmed; '' without one. */
export function typedIn(url: Address): string {
	return url.searchParams.get('q') ?? '';
}

/** What Entdecken searches for: the trimmed query, '' while it is shorter than two characters. */
export function searchedFor(url: Address): string {
	const query = typedIn(url).trim();
	return query.length >= SEARCH_MIN ? query : '';
}

/** Entdecken with this query (or none), keeping the rest of the address (the language). */
export function searchHrefOf(url: Address, query: string): ResolvedPathname {
	const params = new URLSearchParams([...url.searchParams]);
	if (query) params.set('q', query);
	else params.delete('q');
	const rest = params.toString();
	return resolve(rest ? `/app?${rest}` : '/app');
}

/** Entdecken in another language, keeping the search. */
export function languageHrefOf(url: Address, language: Language): ResolvedPathname {
	const params = new URLSearchParams([...url.searchParams]);
	params.set('language', language);
	return resolve(`/app?${params}`);
}

/** How the address follows what was typed. */
export type SearchStep =
	{ kind: 'push' | 'replace'; href: ResolvedPathname } | { kind: 'back' } | { kind: 'none' };

/**
 * The step from the address `url` to what was typed. `pushed`: the current entry of the history
 * is the one the search pushed (`page.state.search`), so Back takes it away.
 */
export function searchStep(url: Address, typed: string, pushed: boolean): SearchStep {
	const query = typed.trim();
	const there = url.searchParams.has('q');
	if (query.length >= SEARCH_MIN) {
		if (there && typedIn(url) === query) return { kind: 'none' };
		return { kind: there ? 'replace' : 'push', href: searchHrefOf(url, query) };
	}
	if (!there) return { kind: 'none' };
	return pushed ? { kind: 'back' } : { kind: 'replace', href: searchHrefOf(url, '') };
}

/** The kinds the search page finds beyond books ("Auch suchen nach"). */
export type AlsoMode = 'series' | 'authors' | 'narrators';

/** The search page for series, authors or narrators, with the same query and language. */
export function alsoSearchHref(
	mode: AlsoMode,
	query: string,
	language: Language | null
): ResolvedPathname {
	const params = new URLSearchParams({ q: query, mode });
	if (language) params.set('language', language);
	return resolve(`/app/search?${params}`);
}
