import type { FullCheck, FullCheckBook, FullCheckCode } from '#lib/api/fullCheck.ts';
import { describe, expect, it } from 'vitest';
import { destinationsOf, estimate, filterBooks, hasAdvice } from './fullCheck';

function book(codes: FullCheckCode[], error: string | null = null): FullCheckBook {
	return {
		library_item_id: codes.length,
		title: 'Titel',
		path: 'Autorin/Titel',
		findings: codes.map((code) => ({ code, detail: null, reasons: [] })),
		error
	};
}

function check(patch: Partial<FullCheck>): FullCheck {
	return {
		books: 100,
		tokens_per_check: 5000,
		max_tokens_per_day: 500_000,
		tokens_24h: 0,
		...patch
	} as FullCheck;
}

describe('estimate', () => {
	it('says what all books cost and whether the daily limit is in the way', () => {
		expect(estimate(check({}))).toEqual({ tokens: 500_000, waits: false });
		expect(estimate(check({ tokens_24h: 1 }))).toEqual({ tokens: 500_000, waits: true });
		expect(estimate(check({ max_tokens_per_day: null }))).toEqual({
			tokens: 500_000,
			waits: false
		});
	});
});

describe('filterBooks', () => {
	const books = [book(['wrong_book', 'chapters']), book(['chapters']), book([], 'kaputt')];

	it('shows all, one kind, or the unchecked ones', () => {
		expect(filterBooks(books, null)).toHaveLength(3);
		expect(filterBooks(books, 'wrong_book')).toEqual([books[0]]);
		expect(filterBooks(books, 'chapters')).toEqual([books[0], books[1]]);
		expect(filterBooks(books, 'failed')).toEqual([books[2]]);
	});
});

describe('destinationsOf', () => {
	it('names each page once, and none for what the card handles', () => {
		expect(destinationsOf(book(['sorting', 'chapters', 'duplicate', 'no_book']))).toEqual([
			'sorting',
			'chapters',
			'duplicates',
			'unmatched'
		]);
		expect(destinationsOf(book(['runtime', 'position']))).toEqual([]);
	});
});

describe('hasAdvice', () => {
	it('is true where the model said something', () => {
		expect(hasAdvice(book(['runtime']))).toBe(true);
		expect(hasAdvice(book([], 'kaputt'))).toBe(true);
		expect(hasAdvice(book(['chapters', 'sorting']))).toBe(false);
	});
});
