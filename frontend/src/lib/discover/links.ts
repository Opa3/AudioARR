import { resolve } from '$app/paths';
import type { ResolvedPathname } from '$app/types';
import type { Language } from '#lib/api/catalog.ts';

/**
 * Addresses of the discover pages (in the request app under /app, docs/entdecken.md). With a
 * language the page opens with that filter.
 */

// `resolve` does not encode parameters. Names can hold characters with a meaning in a path
// ("?", "#", "/"); SvelteKit decodes the parameter again for the page.
function withLanguage(path: ResolvedPathname, language?: Language | null): ResolvedPathname {
	return language ? (`${path}?language=${language}` as ResolvedPathname) : path;
}

export function bookHref(asin: string): ResolvedPathname {
	return resolve('/app/books/[asin]', { asin: encodeURIComponent(asin) });
}

export function seriesHref(asin: string, language?: Language | null): ResolvedPathname {
	return withLanguage(resolve('/app/series/[asin]', { asin: encodeURIComponent(asin) }), language);
}

export function authorHref(name: string, language?: Language | null): ResolvedPathname {
	return withLanguage(resolve('/app/authors/[name]', { name: encodeURIComponent(name) }), language);
}

export function narratorHref(name: string, language?: Language | null): ResolvedPathname {
	return withLanguage(
		resolve('/app/narrators/[name]', { name: encodeURIComponent(name) }),
		language
	);
}
