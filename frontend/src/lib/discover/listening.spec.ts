import { beforeEach, describe, expect, it } from 'vitest';
import type { DiscoverHit, ListeningState } from '#lib/api/discover.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { heardPercent, listeningTime, timeLeft, volumeOf } from './listening.ts';

function state(values: Partial<ListeningState>): ListeningState {
	return { progress: 0.4, finished: false, seconds_left: 3600, at: null, ...values };
}

function hit(series: DiscoverHit['series']): DiscoverHit {
	return {
		asin: 'B0RAD00001',
		title: 'Drohende Schatten',
		subtitle: null,
		authors: ['Robert Jordan'],
		narrators: [],
		series,
		language: 'de',
		abridged: false,
		kind: 'reading',
		runtime_minutes: 900,
		release_date: null,
		cover_url: null,
		book_id: null,
		wish: null,
		owned: true,
		source: 'audible'
	};
}

describe('listening progress', () => {
	beforeEach(() => {
		i18n.locale = 'de';
	});

	it('counts the time left in hours and minutes, never in days', () => {
		expect(listeningTime(32 * 3600 + 5 * 60)).toBe('32 Std 5 Min');
		expect(listeningTime(2 * 3600)).toBe('2 Std');
		expect(listeningTime(12 * 60 + 40)).toBe('13 Min');
		expect(listeningTime(20)).toBe('1 Min');
	});

	it('says how much is left only for a book that is not finished', () => {
		expect(timeLeft(state({ seconds_left: 18_720 }))).toBe('noch 5 Std 12 Min');
		expect(timeLeft(state({ seconds_left: null }))).toBeNull();
		expect(timeLeft(state({ finished: true, seconds_left: null }))).toBeNull();
		i18n.locale = 'en';
		expect(timeLeft(state({ seconds_left: 18_720 }))).toBe('5 h 12 min left');
	});

	it('never shows a started book at zero', () => {
		expect(heardPercent(state({ progress: 0.004 }))).toBe('1 %');
		expect(heardPercent(state({ progress: 0.416 }))).toBe('42 %');
		expect(heardPercent(state({ progress: 0.2, finished: true }))).toBe('100 %');
	});

	it('numbers the next volume in the series both books share', () => {
		const cycle = { name: 'Sturmlicht-Chroniken', asin: 'B0STORM000' };
		const universe = { name: 'Kosmeer', asin: 'B0COSMERE0' };
		const heard = hit([{ ...cycle, position: '1' }]);
		const next = hit([
			{ ...universe, position: '9' },
			{ ...cycle, position: '2' }
		]);

		expect(volumeOf(heard, next)).toBe('2');
		// Without a series in common the first one of the next volume stands in.
		expect(volumeOf(hit([]), next)).toBe('9');
		expect(volumeOf(heard, hit([]))).toBeNull();
	});
});
