import type { CatalogHit } from '#lib/api/catalog.ts';
import { describe, expect, it } from 'vitest';
import { chooseVolumes, positionNumber, volumesOf } from './wishText';

const SERIES = 'B0SERIES01';

function hit(position: string, state: { owned?: boolean; wished?: boolean } = {}): CatalogHit {
	return {
		asin: `B0VOL${position}`,
		title: `Band ${position}`,
		subtitle: null,
		authors: ['Robert Jordan'],
		narrators: [],
		series: [{ name: 'Das Rad der Zeit', position, asin: SERIES }],
		language: 'de',
		abridged: false,
		kind: 'reading',
		runtime_minutes: 900,
		release_date: null,
		cover_url: null,
		book_id: null,
		wish: state.wished ? { id: 1, status: 'searching' } : null,
		owned: state.owned ?? false,
		source: 'audible'
	};
}

const positions = (volumes: ReturnType<typeof volumesOf>) => volumes.map((v) => v.position);

describe('volumes for a wish in own words', () => {
	const volumes = volumesOf(
		[
			hit('3'),
			hit('1', { owned: true }),
			hit('1-3'),
			hit('2', { wished: true }),
			hit('4'),
			hit('5')
		],
		SERIES
	);

	it('orders the volumes and leaves out collections', () => {
		expect(positions(volumes)).toEqual([1, 2, 3, 4, 5]);
		expect(positionNumber('2,5')).toBe(2.5);
		expect(positionNumber('1-3')).toBeNull();
	});

	it('picks the next volumes after the owned and wished ones', () => {
		expect(positions(chooseVolumes(volumes, 'next', [], 2))).toEqual([3, 4]);
		expect(positions(chooseVolumes(volumes, 'next', [], null))).toEqual([3, 4, 5]);
	});

	it('picks missing, all and named volumes that can still be wished', () => {
		expect(positions(chooseVolumes(volumes, 'missing', [], null))).toEqual([3, 4, 5]);
		expect(positions(chooseVolumes(volumes, 'all', [], null))).toEqual([3, 4, 5]);
		expect(positions(chooseVolumes(volumes, 'positions', ['1', '4', 'x'], null))).toEqual([4]);
	});
});
