import { describe, expect, it } from 'vitest';
import type { UnmatchedItem } from '#lib/api/inventory.ts';
import type { BookHit } from '#lib/api/ownBooks.ts';
import { bookFromDraft, draftFromHit, draftFromItem, hasFittingHit } from './ownBook';

const folder: UnmatchedItem = {
	id: 7,
	path: 'Tamsin Vale/The Ash Cycle/01 - Aschenklingen',
	title: 'Aschenklingen',
	authors: ['Tamsin Vale', 'Sam Ortega'],
	series: [{ name: 'The Ash Cycle', sequence: '1' }],
	language: 'de',
	asin: null,
	lookup_failed: null,
	open_reason: null,
	other_language: false,
	abs_item_id: null
};

const hit: BookHit = {
	source: 'dnb',
	title: 'Aschenklingen',
	subtitle: 'Roman',
	authors: ['Tamsin Vale'],
	series: 'Die Asche-Saga',
	position: '4',
	language: 'de',
	year: 2021,
	isbn: '9780000000002',
	publisher: 'Example Press',
	cover_url: null
};

describe('hasFittingHit', () => {
	const query = 'Aschenklingen Tamsin Vale';

	it('is false when the hits are only other books of the author', () => {
		const hits = [
			{ title: 'Rauchklingen', subtitle: null },
			{ title: 'The Ash Cycle 1', subtitle: null }
		];
		expect(hasFittingHit(hits, 'Aschenklingen', query)).toBe(false);
	});

	it('is false without any hit', () => {
		expect(hasFittingHit([], 'Aschenklingen', query)).toBe(false);
	});

	it('finds the title of the folder in a longer title or in the subtitle', () => {
		expect(
			hasFittingHit([{ title: 'Aschenklingen: Band 1', subtitle: null }], 'Aschenklingen', query)
		).toBe(true);
		expect(
			hasFittingHit(
				[{ title: 'The Ash Cycle 1', subtitle: 'Aschenklingen' }],
				'Aschenklingen',
				query
			)
		).toBe(true);
	});

	it('goes by what was searched when the folder is named differently', () => {
		const hits = [{ title: 'Über den Wolken', subtitle: null }];
		expect(hasFittingHit(hits, 'uedw 1', 'über den wolken')).toBe(true);
		expect(hasFittingHit(hits, null, 'Uber den Wolken')).toBe(true);
	});

	it('does not take a short title for a part of a word', () => {
		expect(hasFittingHit([{ title: 'Asche', subtitle: null }], 'Aschenklingen', query)).toBe(false);
	});
});

describe('draftFromItem', () => {
	it('takes what the folder says', () => {
		expect(draftFromItem(folder)).toEqual({
			title: 'Aschenklingen',
			authors: 'Tamsin Vale, Sam Ortega',
			series: 'The Ash Cycle',
			position: '1',
			language: 'de',
			isbn: null,
			publisher: null,
			cover_url: null,
			source: null
		});
	});

	it('leaves unknown fields empty', () => {
		const bare = { ...folder, title: null, authors: [], series: [], language: null };
		expect(draftFromItem(bare)).toMatchObject({
			title: '',
			authors: '',
			series: '',
			position: '',
			language: ''
		});
	});
});

describe('draftFromHit', () => {
	it('takes the book from the hit, series and volume from the folder', () => {
		expect(draftFromHit(hit, folder)).toEqual({
			title: 'Aschenklingen',
			authors: 'Tamsin Vale',
			series: 'The Ash Cycle',
			position: '1',
			language: 'de',
			isbn: '9780000000002',
			publisher: 'Example Press',
			cover_url: null,
			source: 'dnb'
		});
	});

	it('takes series and volume from the hit when the folder has none', () => {
		const draft = draftFromHit(hit, { ...folder, series: [] });
		expect([draft.series, draft.position]).toEqual(['Die Asche-Saga', '4']);
	});

	it('falls back to the folder for authors and language', () => {
		const draft = draftFromHit({ ...hit, authors: [], language: null }, folder);
		expect([draft.authors, draft.language]).toEqual(['Tamsin Vale, Sam Ortega', 'de']);
	});
});

describe('bookFromDraft', () => {
	it('splits the authors and drops empty fields', () => {
		const draft = {
			...draftFromItem(folder),
			authors: ' Tamsin Vale ; Sam Ortega, ',
			series: '  ',
			position: '3'
		};
		expect(bookFromDraft(draft)).toEqual({
			title: 'Aschenklingen',
			authors: ['Tamsin Vale', 'Sam Ortega'],
			language: 'de',
			series: null,
			position: null,
			isbn: null,
			publisher: null,
			cover_url: null,
			source: null
		});
	});

	it('needs a title, an author and a language', () => {
		const draft = draftFromItem(folder);
		expect(bookFromDraft({ ...draft, title: ' ' })).toBeNull();
		expect(bookFromDraft({ ...draft, authors: ' , ' })).toBeNull();
		expect(bookFromDraft({ ...draft, language: '' })).toBeNull();
	});
});
