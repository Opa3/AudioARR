/** The three tabs of the request app (docs/oberflaeche.md#request-app-nutzer). */
import { resolve } from '$app/paths';

export type Tab = 'discover' | 'mine' | 'profile';

/**
 * The pages each tab holds, below `/app`. What the profile's "Mehr" list opens belongs to the
 * profile; what Entdecken leads to (the search with its kinds, a series, an author, a narrator)
 * to Entdecken; the page of one request to "Meine Hörbücher".
 */
const SECTIONS: readonly (readonly [Tab, readonly string[]])[] = [
	['mine', ['/mine', '/requests']],
	['profile', ['/profile', '/watchlist', '/calendar', '/gaps', '/reports']],
	['discover', ['/search', '/series', '/authors', '/narrators']]
];

/**
 * The tab a page of the request app belongs to, or null for a page that stands on its own
 * (the page of a book, which opens from every tab) and for addresses outside the app.
 */
export function tabOf(pathname: string): Tab | null {
	const app = resolve('/app');
	if (pathname !== app && !pathname.startsWith(`${app}/`)) return null;
	const rest = pathname.slice(app.length).replace(/\/+$/, '');
	if (rest === '') return 'discover';
	for (const [tab, prefixes] of SECTIONS) {
		if (prefixes.some((prefix) => rest === prefix || rest.startsWith(`${prefix}/`))) return tab;
	}
	return null;
}
