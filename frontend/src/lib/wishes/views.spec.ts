import type { WishStatus } from '#lib/api/catalog.ts';
import type { WishCounts } from '#lib/api/wishes.ts';
import { wishStatusLabel } from './labels';
import { viewCount, wishViewFrom, wishViewNames, wishViews } from './views';
import { describe, expect, it } from 'vitest';

const statuses = Object.keys(wishStatusLabel) as WishStatus[];

function counts(by: Partial<Record<WishStatus, number>>): WishCounts {
	const by_status = Object.fromEntries(
		statuses.map((status) => [status, by[status] ?? 0])
	) as Record<WishStatus, number>;
	return { total: Object.values(by_status).reduce((sum, count) => sum + count, 0), by_status };
}

describe('views of the wishes page', () => {
	it('puts every status into exactly one view next to "all"', () => {
		const placed = wishViewNames.flatMap((name) => [...wishViews[name]]);
		expect([...placed].sort()).toEqual([...statuses].sort());
	});

	it('counts the wishes of a view', () => {
		const found = counts({ awaiting_approval: 3, searching: 2, not_found: 1, failed: 4 });
		expect(viewCount('all', found)).toBe(10);
		expect(viewCount('awaiting', found)).toBe(3);
		expect(viewCount('running', found)).toBe(3);
		expect(viewCount('attention', found)).toBe(4);
		expect(viewCount('fulfilled', found)).toBe(0);
	});

	it('reads a view from the address and ignores anything else', () => {
		expect(wishViewFrom('attention')).toBe('attention');
		expect(wishViewFrom('open')).toBeNull();
		expect(wishViewFrom(null)).toBeNull();
	});
});
