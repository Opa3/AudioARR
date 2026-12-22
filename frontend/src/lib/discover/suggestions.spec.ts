import { describe, expect, it, vi } from 'vitest';
import {
	createSuggestions,
	focusAfterSuggestion,
	offeredSuggestion,
	type SuggestionSearch
} from './suggestions.ts';

/** A catalog that answers when told to. */
function catalog() {
	const waiting: { query: string; done: (title: string | null) => void; fail: () => void }[] = [];
	const source = vi.fn(
		(query: string) =>
			new Promise<string | null>((done, fail) =>
				waiting.push({ query, done, fail: () => fail(new Error('offline')) })
			)
	);
	return { source, waiting };
}

describe('the suggestion for a search without hits', () => {
	it('asks the catalog once per query', async () => {
		const { source, waiting } = catalog();
		const suggestions = createSuggestions(source);

		const first = suggestions.ask('Hobit');
		const again = suggestions.ask('Hobit');
		expect(source).toHaveBeenCalledOnce();
		waiting[0].done('Der Hobbit');
		expect(await first).toBe('Der Hobbit');
		expect(await again).toBe('Der Hobbit');

		// Coming back to the same search: the answer is known, also when it was none.
		expect(await suggestions.ask('Hobit')).toBe('Der Hobbit');
		void suggestions.ask('xyzq');
		waiting[1].done(null);
		expect(await suggestions.ask('xyzq')).toBeNull();
		expect(source.mock.calls.map(([query]) => query)).toEqual(['Hobit', 'xyzq']);
	});

	it('suggests nothing when the catalog fails, and asks again the next time', async () => {
		const { source, waiting } = catalog();
		const suggestions = createSuggestions(source);

		const failed = suggestions.ask('Hobit');
		waiting[0].fail();
		expect(await failed).toBeNull();

		const next = suggestions.ask('Hobit');
		expect(source).toHaveBeenCalledTimes(2);
		waiting[1].done('Der Hobbit');
		expect(await next).toBe('Der Hobbit');
	});

	it('keeps the answers of the newest queries only', async () => {
		const source = vi.fn(async (query: string) => query.toUpperCase());
		const suggestions = createSuggestions(source, 2);

		await suggestions.ask('aa');
		await suggestions.ask('bb');
		await suggestions.ask('cc');
		await suggestions.ask('cc');
		await suggestions.ask('aa');
		expect(source.mock.calls.map(([query]) => query)).toEqual(['aa', 'bb', 'cc', 'aa']);
	});
});

describe('what the button offers', () => {
	const answer = (title: string | null, query = 'Hobit') => ({ query, title });

	it('is the suggestion, trimmed', () => {
		expect(offeredSuggestion('Hobit', answer(' Der Hobbit '))).toBe('Der Hobbit');
	});

	it('is nothing for an answer that came for another search', () => {
		// "Hobit" answered late, while "Hobbitt" is shown: its suggestion is not for this search.
		expect(offeredSuggestion('Hobbitt', answer('Der Hobbit'))).toBeNull();
		expect(offeredSuggestion('Hobbitt', null)).toBeNull();
		expect(offeredSuggestion('Hobbitt', answer('Der Hobbit', 'Hobbitt'))).toBe('Der Hobbit');
	});

	it('is nothing without a suggestion, for one too short to search, or for the query again', () => {
		expect(offeredSuggestion('Hobit', answer(null))).toBeNull();
		expect(offeredSuggestion('Hobit', answer('  '))).toBeNull();
		expect(offeredSuggestion('Hobit', answer('H'))).toBeNull();
		expect(offeredSuggestion('der hobbit ', answer('Der Hobbit', 'der hobbit '))).toBeNull();
	});
});

describe('where the focus goes after taking the suggestion', () => {
	const search = (changes: Partial<SuggestionSearch> = {}): SuggestionSearch => ({
		query: 'Der Hobbit',
		shown: 'Hobit',
		settled: false,
		failed: false,
		...changes
	});

	it('waits while the address and the results are still on their way', () => {
		expect(
			focusAfterSuggestion('Der Hobbit', search({ query: 'Hobit', settled: true }))
		).toBeNull();
		expect(focusAfterSuggestion('Der Hobbit', search())).toBeNull();
	});

	it('goes to the heading once the results of the suggestion are there', () => {
		expect(focusAfterSuggestion('Der Hobbit', search({ shown: 'Der Hobbit', settled: true }))).toBe(
			'heading'
		);
	});

	it('goes to "Noch einmal versuchen" when that search failed', () => {
		expect(focusAfterSuggestion('Der Hobbit', search({ failed: true }))).toBe('retry');
		// Failed for the search before, still in the address: not yet.
		expect(focusAfterSuggestion('Der Hobbit', search({ query: 'Hobit', failed: true }))).toBeNull();
	});
});
