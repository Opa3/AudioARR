import { describe, expect, it } from 'vitest';
import type { WatchlistItem } from '#lib/api/watchlist.ts';
import type { Wish } from '#lib/api/wishes.ts';
import { savedHits } from './saved.ts';

function item(id: number, changes: Partial<WatchlistItem> = {}): WatchlistItem {
	return {
		id,
		book: {
			id: 100 + id,
			title: `Buch ${id}`,
			authors: ['Frank Schätzing'],
			language: 'de',
			release_date: null,
			asin: `B0SAVED00${id}`,
			cover_url: `https://covers.test/${id}.jpg`,
			series: null,
			position: null
		},
		state: 'released',
		request_on_release: false,
		wish_id: null,
		from_series: null,
		added_at: '2026-11-20T08:00:00Z',
		outcome: null,
		...changes
	};
}

function wish(id: number, changes: Partial<Wish> = {}): Wish {
	return {
		id,
		status: 'searching',
		volumes: [],
		question: null,
		...changes
	} as Wish;
}

describe('savedHits', () => {
	it('makes cover tiles of the bookmarked books', () => {
		const [hit] = savedHits(
			[item(1, { book: { ...item(1).book, series: 'Das Rad der Zeit', position: '2' } })],
			[]
		);
		expect(hit).toMatchObject({
			asin: 'B0SAVED001',
			title: 'Buch 1',
			authors: ['Frank Schätzing'],
			language: 'de',
			cover_url: 'https://covers.test/1.jpg',
			book_id: 101,
			wish: null,
			owned: false,
			locked: false,
			series: [{ name: 'Das Rad der Zeit', position: '2', asin: null }]
		});
	});

	it('says where the own request stands, also for a volume of an own series request', () => {
		const series = wish(20, {
			status: 'searching',
			volumes: [wish(21, { status: 'awaiting_approval' })]
		});
		const hits = savedHits(
			[item(1, { state: 'requested', wish_id: 20 }), item(2, { state: 'requested', wish_id: 21 })],
			[series]
		);
		expect(hits.map((hit) => hit.wish)).toEqual([
			{ id: 20, status: 'searching', mine: true, asks_you: false },
			{ id: 21, status: 'awaiting_approval', mine: true, asks_you: false }
		]);
	});

	it('says nothing of someone else’s request, and "In der Bibliothek" for a book there', () => {
		const hits = savedHits(
			[item(1, { state: 'requested', wish_id: 99 }), item(2, { state: 'owned' })],
			[]
		);
		expect(hits[0]).toMatchObject({ wish: null, owned: false });
		expect(hits[1]).toMatchObject({ wish: null, owned: true, locked: true });
	});

	it('leaves out a book without an edition to open', () => {
		expect(savedHits([item(1, { book: { ...item(1).book, asin: null } })], [])).toEqual([]);
	});
});
