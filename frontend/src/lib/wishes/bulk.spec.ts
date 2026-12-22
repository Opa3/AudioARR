import type { Wish, WishAction } from '#lib/api/wishes.ts';
import type { WishStatus } from '#lib/api/catalog.ts';
import {
	cancellable,
	failureLines,
	idsThatFit,
	retryable,
	selectable,
	wishCauseFrom,
	wishCauseNames
} from './bulk';
import { describe, expect, it } from 'vitest';

function wish(id: number, status: WishStatus, actions: WishAction[], title = `Buch ${id}`): Wish {
	return { id, status, actions, book: { id, title }, series: null } as unknown as Wish;
}

const waiting = wish(1, 'awaiting_approval', ['approve', 'reject', 'cancel']);
const stuck = wish(2, 'needs_attention', ['decide', 'cancel']);
const failed = wish(3, 'failed', ['retry', 'pick_release', 'cancel']);
const cancelled = wish(4, 'cancelled', ['retry']);
const downloading = wish(5, 'downloading', ['cancel']);
const fulfilled = wish(6, 'fulfilled', []);
const series = wish(7, 'needs_attention', ['cancel']);

describe('what several wishes can be asked at once', () => {
	it('retries failed and cancelled wishes and those that wait for a decision', () => {
		expect(
			[waiting, stuck, failed, cancelled, downloading, fulfilled, series].filter(retryable)
		).toEqual([stuck, failed, cancelled]);
	});

	it('cancels what is open, but not what waits for approval or has failed', () => {
		expect(
			[waiting, stuck, failed, cancelled, downloading, fulfilled, series].filter(cancellable)
		).toEqual([stuck, downloading, series]);
	});

	it('offers a checkbox for a wish an action fits', () => {
		expect([waiting, stuck, failed, cancelled, downloading, fulfilled].map(selectable)).toEqual([
			true,
			true,
			true,
			true,
			true,
			false
		]);
	});

	it('picks the chosen wishes an action fits', () => {
		const all = [waiting, stuck, failed, cancelled, downloading];
		expect(idsThatFit(all, [1, 2, 3, 5, 99], retryable)).toEqual([2, 3]);
		expect(idsThatFit(all, [1, 2, 3, 5, 99], cancellable)).toEqual([2, 5]);
		expect(idsThatFit(all, [], cancellable)).toEqual([]);
	});

	it('names each wish that did not work', () => {
		const lines = failureLines(
			{
				done: [2],
				failed: [
					{ wish_id: 3, message: 'Der Import braucht eine Entscheidung' },
					{ wish_id: 99, message: 'Wunsch 99 gibt es nicht' }
				]
			},
			[stuck, failed]
		);
		expect(lines).toEqual([
			'Buch 3: Der Import braucht eine Entscheidung',
			'#99: Wunsch 99 gibt es nicht'
		]);
	});

	it('reads a cause from the address and ignores anything else', () => {
		expect(wishCauseNames.map(wishCauseFrom)).toEqual(['import', 'download', 'failed']);
		expect(wishCauseFrom('all')).toBeNull();
		expect(wishCauseFrom(null)).toBeNull();
	});
});
