import { describe, expect, it } from 'vitest';
import type { GapSeries, GapVolume } from '#lib/api/gaps.ts';
import {
	holeVolumes,
	laterVolumes,
	openVolumes,
	orderSeries,
	positionRanges,
	skipForHoles
} from './gaps';

function volume(position: string | null, changes: Partial<GapVolume> = {}): GapVolume {
	return {
		book_id: Number(position ?? 0) * 10,
		asin: `B0VOLUME${position ?? 'X'}`,
		position,
		title: `Band ${position}`,
		state: 'missing',
		owned_as: null,
		omnibus: false,
		counted: true,
		hole: false,
		announced: false,
		requestable: true,
		release_date: null,
		hit: null,
		...changes
	};
}

const owned = (position: string): GapVolume =>
	volume(position, { state: 'owned', asin: null, requestable: false });

function series(name: string, volumes: GapVolume[], changes: Partial<GapSeries> = {}): GapSeries {
	const asked = volumes.filter((entry) => entry.requestable);
	return {
		series_id: name.length,
		asin: null,
		name,
		language: 'de',
		author: 'Autorin',
		wish: null,
		total: volumes.filter((entry) => entry.counted).length,
		owned: volumes.filter((entry) => entry.state === 'owned').length,
		wished: volumes.filter((entry) => entry.state === 'wished').length,
		missing: asked.length,
		holes: asked.filter((entry) => entry.hole).length,
		volumes_checked_at: '2026-11-22T10:00:00Z',
		unknown_positions: [],
		skip_asins: [],
		volumes,
		...changes
	};
}

describe('positionRanges', () => {
	it('joins neighbouring whole numbers', () => {
		expect(positionRanges(['3', '6', '7', '8', '10'])).toBe('3, 6–8, 10');
		expect(positionRanges(['1', '2'])).toBe('1–2');
		expect(positionRanges(['4'])).toBe('4');
	});

	it('keeps numbers between volumes on their own', () => {
		expect(positionRanges(['0.5', '1', '2', '2.5', '3'])).toBe('0.5, 1–2, 2.5, 3');
	});

	it('skips volumes without a number and cuts long lists', () => {
		expect(positionRanges([null, '2', null])).toBe('2');
		expect(positionRanges(['1', '3', '5', '7', '9', '11', '13'])).toBe('1, 3, 5, 7, 9, …');
		expect(positionRanges([])).toBe('');
	});
});

describe('volumes of a card', () => {
	const rad = series('Das Rad der Zeit', [
		owned('1'),
		volume('1-3', { omnibus: true, counted: false, requestable: false }),
		volume('2', { hole: true }),
		owned('3'),
		volume('4', { state: 'wished', requestable: false }),
		volume('5'),
		volume(null, { requestable: false })
	]);

	it('lists what is not there, without the omnibus', () => {
		expect(openVolumes(rad).map((entry) => entry.position)).toEqual(['2', '4', '5', null]);
	});

	it('tells holes from the series going on', () => {
		expect(holeVolumes(rad).map((entry) => entry.position)).toEqual(['2']);
		expect(laterVolumes(rad).map((entry) => entry.position)).toEqual(['5']);
	});

	it('names what to leave out to ask only for the holes', () => {
		expect(skipForHoles({ ...rad, skip_asins: ['B0INTHEBOX'] })).toEqual([
			'B0INTHEBOX',
			'B0VOLUME5'
		]);
		const unnamed = series('x', [owned('1'), volume('2', { asin: null })]);
		expect(skipForHoles(unnamed)).toBeNull();
	});
});

describe('orderSeries', () => {
	it('puts first what is closest to complete, holes before a series that goes on', () => {
		const many = series('Viele', [owned('9'), ...['1', '2', '3', '4'].map((p) => volume(p))]);
		const goesOn = series('Geht weiter', [owned('1'), volume('2')]);
		const hole = series('Loch', [owned('2'), volume('1', { hole: true })]);
		const underway = series('Unterwegs', [
			owned('1'),
			volume('2', { state: 'wished', requestable: false })
		]);

		const ordered = orderSeries([many, underway, goesOn, hole]);

		expect(ordered.map((entry) => entry.name)).toEqual([
			'Loch',
			'Geht weiter',
			'Viele',
			'Unterwegs'
		]);
	});

	it('keeps the order of the backend among equals', () => {
		const first = series('A', [owned('1'), volume('2')]);
		const second = series('B', [owned('1'), volume('2')]);

		expect(orderSeries([first, second]).map((entry) => entry.name)).toEqual(['A', 'B']);
	});
});
