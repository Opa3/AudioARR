import { describe, expect, it } from 'vitest';
import type { Ebook } from '#lib/api/ebooks.ts';
import {
	currentEbooks,
	ebookOf,
	ebookStep,
	frontsOf,
	GAP,
	groupsOf,
	measuresFor,
	perShelf,
	shelfCount,
	shelfOf,
	spineOf,
	surname,
	wishStep,
	wordsOf,
	type Media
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
	portrait_url: null,
	library_url: null,
	asin: 'B000000001',
	status: 'searching',
	status_message: null,
	progress: null,
	eta_seconds: null,
	size_bytes: null,
	file_format: null,
	requested_by: 'alex',
	followers: [],
	created_at: '2026-01-01T00:00:00Z',
	done_at: null,
	ready_at: null,
	actions: [],
	...changes
});

describe('spineOf', () => {
	const book = (asin: string, runtime_minutes: number | null = null) => ({ asin, runtime_minutes });

	it('gives a book the same spine every time, within the measures of the shelf', () => {
		for (const width of [346, 948]) {
			const measures = measuresFor(width);
			for (const asin of ['B000000001', 'B000000002', 'x', '']) {
				const spine = spineOf(book(asin), measures);
				expect(spine).toEqual(spineOf(book(asin), measures));
				expect(spine.colour).toBeGreaterThanOrEqual(1);
				expect(spine.colour).toBeLessThanOrEqual(8);
				expect(spine.width).toBeGreaterThanOrEqual(measures.spine[0]);
				expect(spine.width).toBeLessThanOrEqual(measures.spine[1]);
				expect(spine.height).toBeGreaterThanOrEqual(measures.height[0]);
				expect(spine.height).toBeLessThanOrEqual(measures.height[1]);
			}
		}
	});

	it('is thicker the longer the book is', () => {
		const measures = measuresFor(948);
		const width = (minutes: number) => spineOf(book('B000000001', minutes), measures).width;

		expect(width(90)).toBe(measures.spine[0]);
		expect(width(700)).toBeGreaterThan(width(300));
		expect(width(3000)).toBe(measures.spine[1]);
	});
});

describe('wordsOf', () => {
	const spine = { colour: 1, width: 40, height: 240 };

	it('names the author where the title leaves room', () => {
		expect(wordsOf('Der Schwarm', 'Schätzing', spine)).toEqual({ author: true, small: false });
		expect(wordsOf('Die Känguru-Chroniken', 'Kling', spine)).toEqual({
			author: false,
			small: false
		});
	});

	it('sets a long title or a long word in smaller letters', () => {
		const title = 'Eine kurze Geschichte der Menschheit und der Welt';

		expect(wordsOf(title, 'Harari', spine)).toEqual({ author: false, small: true });
		expect(wordsOf('Der Buchspazierer', 'Henn', { ...spine, height: 158 }).small).toBe(true);
	});
});

describe('shelves', () => {
	/** What the books of a shelf take when all of them are as thick as can be. */
	function taken(books: number, fronts: number, width: number, media: Media): number {
		const { front, spine } = measuresFor(width, media);
		return fronts * front + (books - fronts) * spine[1] + (books - 1) * GAP;
	}

	it('turns one cover to the front on a phone, two on a desktop, more on a wide monitor', () => {
		const full = (width: number) => {
			const books = perShelf(width, measuresFor(width));
			return [books, frontsOf(books, width, measuresFor(width))];
		};

		expect(full(346)).toEqual([5, 1]);
		expect(full(948)).toEqual([11, 2]);
		expect(full(2036)).toEqual([24, 4]);
	});

	it('gives an e-book an upright cover as tall as the shelf allows', () => {
		for (const width of [346, 948]) {
			const { front, edge, height } = measuresFor(width, 'ebook');
			expect(height[1] / (front - edge)).toBeCloseTo(1.5, 1);
			expect(front).toBeLessThan(measuresFor(width).front);
		}
	});

	it.each(['audio', 'ebook'] as const)('never puts more on a shelf than fits: %s', (media) => {
		for (let width = 260; width <= 2100; width += 7) {
			const measures = measuresFor(width, media);
			const books = perShelf(width, measures);
			for (let count = 1; count <= books; count++) {
				const fronts = frontsOf(count, width, measures);
				expect(fronts).toBeGreaterThanOrEqual(1);
				expect(fronts).toBeLessThanOrEqual(count);
				expect(taken(count, fronts, width, media)).toBeLessThanOrEqual(width);
			}
		}
	});

	it('shows all covers when only a few books are found', () => {
		expect(frontsOf(1, 346, measuresFor(346))).toBe(1);
		expect(frontsOf(2, 346, measuresFor(346))).toBe(2);
		expect(frontsOf(4, 948, measuresFor(948))).toBe(4);
	});

	it('splits the books into shelves', () => {
		const books = [1, 2, 3, 4, 5, 6, 7, 8, 9];

		expect(shelfCount(books.length, 4)).toBe(3);
		expect(shelfOf(books, 0, 4)).toEqual([1, 2, 3, 4]);
		expect(shelfOf(books, 2, 4)).toEqual([9]);
		expect(shelfCount(0, 4)).toBe(1);
	});

	it('spreads the covers evenly: one for each group of neighbours', () => {
		expect(groupsOf([1, 2, 3, 4, 5, 6, 7], 2)).toEqual([
			[1, 2, 3, 4],
			[5, 6, 7]
		]);
		expect(groupsOf([1, 2, 3, 4, 5], 3)).toEqual([[1, 2], [3, 4], [5]]);
		expect(groupsOf([1, 2], 2)).toEqual([[1], [2]]);
		expect(groupsOf([], 2)).toEqual([]);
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
