import { afterEach, describe, expect, it } from 'vitest';
import {
	forgetWishes,
	knownMark,
	knownWishes,
	rememberLoaded,
	rememberWish,
	sameWish,
	wishOf,
	withdrawnHere
} from './known.svelte.ts';

describe('known requests', () => {
	afterEach(() => forgetWishes());

	it('give every edition of a book the same request', () => {
		rememberWish(['B0DE000001', 'B0DE000002', 'B0DE000001'], {
			id: 7,
			status: 'awaiting_approval',
			mine: true
		});

		expect(knownWishes.size).toBe(2);
		expect(knownWishes.get('B0DE000002')).toEqual({
			id: 7,
			status: 'awaiting_approval',
			mine: true
		});
	});

	it('go before what an older hit says, also when there is none any more', () => {
		const hit = { asin: 'B0DE000001', wish: { id: 7, status: 'searching' as const, mine: true } };
		expect(wishOf(hit)).toBe(hit.wish);

		rememberWish([hit.asin], null);
		expect(wishOf(hit)).toBeNull();
		expect(wishOf({ asin: 'B0OTHER001', wish: null })).toBeNull();
	});

	it('keep a copy, not the object they were given', () => {
		const wish = { id: 7, status: 'pending' as const, mine: true };
		rememberWish(['B0DE000001'], wish);
		wish.status = 'searching' as never;

		expect(knownWishes.get('B0DE000001')?.status).toBe('pending');
	});

	it('keep what was learnt while a load was on its way', () => {
		rememberLoaded(['B0DE000001', 'B0DE000002'], null, knownMark());
		const mark = knownMark();
		// The request goes through while the book is still being loaded …
		rememberWish(['B0DE000001'], { id: 7, status: 'awaiting_approval', mine: true });
		// … and the answer of the load, asked for before, knows nothing of it.
		rememberLoaded(['B0DE000001', 'B0DE000002'], null, mark);

		expect(knownWishes.get('B0DE000001')?.id).toBe(7);
		expect(knownWishes.get('B0DE000002')).toBeNull();

		// A load asked for after the request says what the server says.
		rememberLoaded(['B0DE000001'], { id: 7, status: 'searching', mine: true }, knownMark());
		expect(knownWishes.get('B0DE000001')?.status).toBe('searching');
	});

	it('keep whether a question waits, and hear when it no longer does', () => {
		rememberWish(['B0DE000001'], { id: 7, status: 'searching', mine: true, asks_you: true });
		expect(knownWishes.get('B0DE000001')?.asks_you).toBe(true);
		// Answered: the same request in the same status, but nothing waits any more.
		rememberWish(['B0DE000001'], { id: 7, status: 'searching', mine: true, asks_you: false });
		expect(knownWishes.get('B0DE000001')?.asks_you).toBe(false);
	});

	it('forget the requests withdrawn here with the rest', () => {
		withdrawnHere.add(7);
		rememberWish(['B0DE000001'], null);

		forgetWishes();

		expect(withdrawnHere.size).toBe(0);
		expect(knownWishes.size).toBe(0);
	});

	it('compare by request and status', () => {
		expect(sameWish(null, null)).toBe(true);
		expect(sameWish(null, { id: 1, status: 'pending' })).toBe(false);
		expect(sameWish({ id: 1, status: 'pending' }, { id: 1, status: 'pending', mine: true })).toBe(
			true
		);
		expect(sameWish({ id: 1, status: 'pending' }, { id: 1, status: 'searching' })).toBe(false);
		expect(sameWish({ id: 1, status: 'pending' }, { id: 2, status: 'pending' })).toBe(false);
	});
});
