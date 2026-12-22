import { describe, expect, it } from 'vitest';
import {
	alsoSearchHref,
	languageHrefOf,
	searchedFor,
	searchHrefOf,
	searchStep,
	SEARCH_MIN,
	typedIn
} from './search.ts';

const at = (path: string) => new URL(path, 'https://audioarr.example');

describe('what Entdecken searches for', () => {
	it('is the trimmed query from two characters on', () => {
		expect(SEARCH_MIN).toBe(2);
		expect(searchedFor(at('/app?q=%20Kling%20'))).toBe('Kling');
		expect(searchedFor(at('/app?q=ab'))).toBe('ab');
		expect(searchedFor(at('/app?q=a'))).toBe('');
		expect(searchedFor(at('/app?q=%20a%20'))).toBe('');
		expect(searchedFor(at('/app'))).toBe('');
	});

	it('gives the field what the address holds, as it was typed', () => {
		expect(typedIn(at('/app?q=Der%20Schw'))).toBe('Der Schw');
		expect(typedIn(at('/app?language=en'))).toBe('');
	});
});

describe('the address of a search', () => {
	it('keeps the language and drops the query once it is empty', () => {
		expect(searchHrefOf(at('/app?language=en'), 'Kling')).toBe('/app?language=en&q=Kling');
		expect(searchHrefOf(at('/app?q=Kling&language=en'), '')).toBe('/app?language=en');
		expect(searchHrefOf(at('/app?q=Kling'), '')).toBe('/app');
		expect(searchHrefOf(at('/app'), 'Der Schwarm')).toBe('/app?q=Der+Schwarm');
	});

	it('keeps the query when the language changes', () => {
		expect(languageHrefOf(at('/app?q=Kling&language=de'), 'en')).toBe('/app?q=Kling&language=en');
		expect(languageHrefOf(at('/app'), 'de')).toBe('/app?language=de');
	});
});

describe('how the history follows the typing', () => {
	it('pushes one entry when the search starts, and replaces it while typing on', () => {
		expect(searchStep(at('/app'), 'Kl', false)).toEqual({ kind: 'push', href: '/app?q=Kl' });
		expect(searchStep(at('/app?q=Kl'), 'Kli', true)).toEqual({
			kind: 'replace',
			href: '/app?q=Kli'
		});
		// Spaces around the words change nothing.
		expect(searchStep(at('/app?q=Kling'), 'Kling ', true)).toEqual({ kind: 'none' });
	});

	it('goes back under two characters when the search pushed the entry', () => {
		expect(searchStep(at('/app?q=Kl'), 'K', true)).toEqual({ kind: 'back' });
		expect(searchStep(at('/app?q=Kl'), '', true)).toEqual({ kind: 'back' });
	});

	it('replaces an entry it did not push: reloaded, or come from a link', () => {
		expect(searchStep(at('/app?q=Kling&language=de'), '', false)).toEqual({
			kind: 'replace',
			href: '/app?language=de'
		});
		// A query too short to search was there already: typing on replaces it.
		expect(searchStep(at('/app?q=K'), 'Kl', false)).toEqual({ kind: 'replace', href: '/app?q=Kl' });
	});

	it('does nothing without a search to start or to end', () => {
		expect(searchStep(at('/app'), 'K', false)).toEqual({ kind: 'none' });
		expect(searchStep(at('/app?language=en'), '', false)).toEqual({ kind: 'none' });
	});
});

describe('"Auch suchen nach"', () => {
	it('leads to the search page for series, authors or narrators, in the same language', () => {
		expect(alsoSearchHref('series', 'Kling', 'de')).toBe(
			'/app/search?q=Kling&mode=series&language=de'
		);
		expect(alsoSearchHref('narrators', 'Der Schwarm', null)).toBe(
			'/app/search?q=Der+Schwarm&mode=narrators'
		);
	});
});
