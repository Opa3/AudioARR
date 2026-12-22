import { describe, expect, it } from 'vitest';
import type { CatalogHit, SeriesPreview } from '#lib/api/catalog.ts';
import type { Me } from '#lib/api/users.ts';
import { roomFor, seriesCounts } from './seriesRequest.ts';

function volume(position: string | null, changes: Partial<CatalogHit> = {}): CatalogHit {
	return {
		asin: `B0RAD${(position ?? 'none').padStart(5, '0')}`,
		title: `Band ${position}`,
		subtitle: null,
		authors: ['Robert Jordan'],
		narrators: [],
		series: [{ asin: 'B0WOTDE000', name: 'Das Rad der Zeit', position }],
		language: 'de',
		abridged: false,
		kind: null,
		runtime_minutes: null,
		release_date: null,
		cover_url: null,
		book_id: null,
		wish: null,
		owned: false,
		source: 'audible',
		...changes
	};
}

function me(limits: Me['limits'], usage: Me['usage']): Me {
	return { login: 'anna', limits, usage } as Me;
}

describe('seriesCounts', () => {
	it('counts what is there, what is asked for and what a series wish would add', () => {
		const preview: SeriesPreview = {
			asin: 'B0WOTDE000',
			name: 'Das Rad der Zeit',
			language: 'de',
			series_id: null,
			wish: null,
			missing: 2,
			volumes: [
				volume('1', { owned: true }),
				volume('2', { wish: { id: 4, status: 'searching' } }),
				volume('3'),
				volume('4'),
				// A box and an entry without a position are no volumes of their own.
				volume('1-3'),
				volume(null)
			]
		};

		expect(seriesCounts(preview)).toEqual({ volumes: 6, owned: 1, requested: 1, missing: 2 });
	});
});

describe('roomFor', () => {
	it('knows no limit for admins and before the profile is loaded', () => {
		expect(roomFor(null)).toBeNull();
		expect(
			roomFor(
				me(
					{ max_open_wishes: null, max_wishes_per_week: null },
					{ open_wishes: 9, wishes_this_week: 9 }
				)
			)
		).toBeNull();
	});

	it('takes the tighter of the two limits and never goes below nothing', () => {
		const limits = { max_open_wishes: 20, max_wishes_per_week: 10 };

		expect(roomFor(me(limits, { open_wishes: 5, wishes_this_week: 4 }))).toBe(6);
		expect(roomFor(me(limits, { open_wishes: 18, wishes_this_week: 4 }))).toBe(2);
		expect(roomFor(me(limits, { open_wishes: 25, wishes_this_week: 4 }))).toBe(0);
		expect(
			roomFor(
				me(
					{ max_open_wishes: null, max_wishes_per_week: 10 },
					{ open_wishes: 50, wishes_this_week: 7 }
				)
			)
		).toBe(3);
	});
});
