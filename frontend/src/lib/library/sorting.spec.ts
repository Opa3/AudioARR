import { describe, expect, it } from 'vitest';
import type { AuthorSummary, LibraryBook } from '#lib/api/library.ts';
import { authorSorts, bookSorts, findAuthors, pickSort, sortAuthors, sortDay } from './sorting';

function author(name: string, changes: Partial<AuthorSummary> = {}): AuthorSummary {
	return {
		id: 1,
		name,
		image_url: null,
		monitored: false,
		series: 0,
		added_at: null,
		books: 0,
		owned: 0,
		wished: 0,
		missing: 0,
		...changes
	};
}

function book(changes: Partial<LibraryBook> = {}): LibraryBook {
	return {
		id: 1,
		title: 'Ein Buch',
		subtitle: null,
		language: 'de',
		authors: [],
		series: [],
		cover_url: null,
		state: 'owned',
		wish: null,
		library_item_id: 1,
		...changes
	};
}

const names = (authors: AuthorSummary[]): string[] => authors.map((entry) => entry.name);

describe('pickSort', () => {
	it('takes what the address asks for', () => {
		expect(pickSort('added', bookSorts)).toBe('added');
		expect(pickSort('books', authorSorts)).toBe('books');
	});

	it('falls back to the first order for none, an unknown one and one of the other list', () => {
		expect(pickSort(null, bookSorts)).toBe('title');
		expect(pickSort('size', bookSorts)).toBe('title');
		expect(pickSort('released', authorSorts)).toBe('name');
	});
});

describe('findAuthors', () => {
	const all = [author('Özlem Groß'), author('Paul Zander')];

	it('finds names whatever their capitals and umlauts', () => {
		for (const typed of ['öz', 'ÖZLEM', 'ozl', ' gross ', 'groß']) {
			expect(names(findAuthors(all, typed)), typed).toEqual(['Özlem Groß']);
		}
	});

	it('shows everyone while nothing is typed', () => {
		expect(findAuthors(all, ' ')).toHaveLength(2);
		expect(findAuthors(all, 'xyz')).toEqual([]);
	});
});

describe('sortAuthors', () => {
	const all = [
		author('Zoe', { owned: 3, added_at: '2026-12-01T08:00:00Z' }),
		author('Paul', { owned: 1 }),
		author('Özlem', { owned: 3, added_at: '2026-12-20T08:00:00Z' }),
		author('Anna', { owned: 0 })
	];

	it('sorts names from A to Z, umlauts where a reader looks for them', () => {
		expect(names(sortAuthors(all, 'name', 'de'))).toEqual(['Anna', 'Özlem', 'Paul', 'Zoe']);
	});

	it('puts the newest first and those without a book at the end, by name', () => {
		expect(names(sortAuthors(all, 'added', 'de'))).toEqual(['Özlem', 'Zoe', 'Anna', 'Paul']);
	});

	it('puts those with the most books first, equal ones by name', () => {
		expect(names(sortAuthors(all, 'books', 'de'))).toEqual(['Özlem', 'Zoe', 'Paul', 'Anna']);
	});

	it('leaves the list itself alone', () => {
		sortAuthors(all, 'name', 'de');
		expect(names(all)).toEqual(['Zoe', 'Paul', 'Özlem', 'Anna']);
	});
});

describe('sortDay', () => {
	const dated = book({ added_at: '2026-12-20T12:00:00Z', release_date: '2024-05-01' });

	it('shows the day the order is about', () => {
		expect(sortDay(dated, 'added', 'de', '2026-12-23')).toEqual({
			label: 'library.addedOn',
			date: '20.12.2026'
		});
		expect(sortDay(dated, 'released', 'de', '2026-12-23')).toEqual({
			label: 'calendar.releasedAt',
			date: '01.05.2024'
		});
		expect(sortDay(dated, 'released', 'de', '2024-04-30')?.label).toBe('calendar.releasedOn');
	});

	it('shows nothing in the other orders and without a day', () => {
		expect(sortDay(dated, 'title', 'de', '2026-12-23')).toBeNull();
		expect(sortDay(book(), 'added', 'de', '2026-12-23')).toBeNull();
		expect(sortDay(book({ release_date: null }), 'released', 'de', '2026-12-23')).toBeNull();
	});
});
