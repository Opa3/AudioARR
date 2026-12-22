import { describe, expect, it } from 'vitest';
import type { Wish } from '#lib/api/wishes.ts';
import { concerns, mayWithdraw, ownActions, requestBookAsin, requestHref } from './requests';

const volume = { id: 8, parent_id: 7, status: 'pending', volumes: [] } as unknown as Wish;
const series = {
	id: 7,
	parent_id: null,
	status: 'searching',
	volumes: [volume],
	actions: ['cancel', 'approve', 'search']
} as unknown as Wish;

describe('own requests in the request app', () => {
	it('offers withdrawing only', () => {
		expect(ownActions(series).actions).toEqual(['cancel']);
		expect(series.actions).toHaveLength(3);
	});

	it('offers withdrawing only while "Rückgängig" can put the request back', () => {
		const book = { ...series, volumes: [], actions: ['cancel'] } as Wish;
		for (const status of ['awaiting_approval', 'pending', 'searching', 'not_found'] as const) {
			expect(mayWithdraw({ ...book, status })).toBe(true);
		}
		// What someone who manages requests may still cancel on the server: not in the app.
		for (const status of ['downloading', 'importing', 'needs_attention', 'failed'] as const) {
			expect(mayWithdraw({ ...book, status })).toBe(false);
			expect(ownActions({ ...book, status }).actions).toEqual([]);
		}
		expect(mayWithdraw({ ...book, actions: [] })).toBe(false);
		expect(mayWithdraw({ ...book, parent_id: 7 })).toBe(false);
		// A series whose volume is downloaded already.
		const loading = { ...volume, status: 'downloading' } as Wish;
		expect(mayWithdraw(series)).toBe(true);
		expect(mayWithdraw({ ...series, volumes: [volume, loading] })).toBe(false);
	});

	it('hears events of the request and its volumes', () => {
		expect(concerns(series, { wish_id: 7 })).toBe(true);
		expect(concerns(series, { wish_id: 8 })).toBe(true);
		expect(concerns(series, { wish_id: 9 })).toBe(false);
		expect(concerns(series, { wish_id: null })).toBe(false);
	});

	it('open on their book, a series and a book without ASIN on their own page', () => {
		const book = { id: 4, series: null, book: { asin: 'B0DE000001' } } as unknown as Wish;
		const noAsin = { id: 5, series: null, book: { asin: null } } as unknown as Wish;
		const whole = {
			id: 6,
			series: { id: 3, name: 'The Expanse', language: 'en' },
			book: null
		} as unknown as Wish;

		expect(requestBookAsin(book)).toBe('B0DE000001');
		expect(requestHref(book)).toBe('/app/books/B0DE000001');
		expect(requestBookAsin(noAsin)).toBeNull();
		expect(requestHref(noAsin)).toBe('/app/requests/5');
		expect(requestBookAsin(whole)).toBeNull();
		expect(requestHref(whole)).toBe('/app/requests/6');
	});
});
