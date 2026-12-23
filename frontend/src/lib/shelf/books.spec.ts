import { describe, expect, it } from 'vitest';
import type { Ebook } from '#lib/api/ebooks.ts';
import {
	currentEbooks,
	ebookOf,
	ebookStep,
	shelfCount,
	shelfOf,
	spineOf,
	spinesPerShelf,
	surname,
	wishStep
} from './books.ts';

const ebook = (changes: Partial<Ebook>): Ebook => ({
	id: 1,
	title: 'Der Hobbit',
	authors: ['J. R. R. Tolkien'],
	series: null,
	series_position: null,
	language: 'de',
	year: null,
	cover_url: null,
	asin: 'B000000001',
	status: 'searching',
	status_message: null,
	progress: null,
	eta_seconds: null,
	size_bytes: null,
	file_format: null,
	requested_by: 'alex',
	created_at: '2026-01-01T00:00:00Z',
	done_at: null,
	actions: [],
	...changes
});

describe('spineOf', () => {
	it('gives a book the same spine every time, within the measures of the shelf', () => {
		for (const key of ['B000000001', 'B000000002', 'x', '']) {
			const spine = spineOf(key);
			expect(spine).toEqual(spineOf(key));
			expect(spine.colour).toBeGreaterThanOrEqual(1);
			expect(spine.colour).toBeLessThanOrEqual(8);
			expect(spine.width).toBeGreaterThanOrEqual(36);
			expect(spine.width).toBeLessThanOrEqual(52);
			expect(spine.height).toBeGreaterThanOrEqual(0.78);
			expect(spine.height).toBeLessThanOrEqual(1);
		}
	});
});

describe('shelves', () => {
	it('fits spines beside the face-out cover, never fewer than three', () => {
		expect(spinesPerShelf(358, 120)).toBe(4);
		expect(spinesPerShelf(900, 180)).toBe(12);
		expect(spinesPerShelf(100, 120)).toBe(3);
	});

	it('splits the books into shelves, the first of each facing out', () => {
		const books = [1, 2, 3, 4, 5, 6, 7, 8, 9];

		expect(shelfCount(books.length, 3)).toBe(3);
		expect(shelfOf(books, 0, 3)).toEqual([1, 2, 3, 4]);
		expect(shelfOf(books, 2, 3)).toEqual([9]);
		expect(shelfCount(0, 3)).toBe(1);
	});

	it('names the surname on a spine', () => {
		expect(surname('J. R. R. Tolkien')).toBe('Tolkien');
		expect(surname('Homer')).toBe('Homer');
	});
});

describe('steps', () => {
	it('follows a request to the shelf and ends without one', () => {
		expect(wishStep('pending')).toBe(0);
		expect(wishStep('downloading')).toBe(1);
		expect(wishStep('converting')).toBe(2);
		expect(wishStep('fulfilled')).toBe(3);
		expect(wishStep('cancelled')).toBeNull();
		expect(ebookStep('not_found')).toBe(0);
		expect(ebookStep('downloading')).toBe(1);
		expect(ebookStep('done')).toBe(3);
		expect(ebookStep('rejected')).toBeNull();
	});
});

describe('e-book requests', () => {
	it('finds the request of a hit unless it ended without the book', () => {
		const own = [
			ebook({ id: 2, status: 'cancelled' }),
			ebook({ id: 1, status: 'done' }),
			ebook({ id: 3, asin: null })
		];

		expect(ebookOf({ asin: 'B000000001' }, own)?.id).toBe(1);
		expect(ebookOf({ asin: 'B000000009' }, own)).toBeNull();
	});

	it('lists what is open and what arrived in the last days', () => {
		const now = Date.parse('2026-02-01T00:00:00Z');
		const own = [
			ebook({ id: 1, status: 'searching' }),
			ebook({ id: 2, status: 'done', done_at: '2026-01-30T00:00:00Z' }),
			ebook({ id: 3, status: 'done', done_at: '2026-01-02T00:00:00Z' }),
			ebook({ id: 4, status: 'cancelled' })
		];

		expect(currentEbooks(own, now).map((item) => item.id)).toEqual([1, 2]);
	});
});
