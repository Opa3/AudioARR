import type { CalendarHit, CalendarReason } from '#lib/api/discover.ts';
import { describe, expect, it } from 'vitest';
import {
	fullDayLabel,
	groupByMonth,
	isPersonal,
	monthLabel,
	shownReasons,
	weekdayLabel
} from './calendar';

function hit(asin: string, release_date: string, reasons: CalendarReason[] = []): CalendarHit {
	return {
		asin,
		title: asin,
		subtitle: null,
		authors: [],
		narrators: [],
		series: [],
		language: 'de',
		abridged: false,
		kind: 'reading',
		runtime_minutes: null,
		release_date,
		cover_url: null,
		book_id: null,
		wish: null,
		owned: false,
		source: 'audible',
		reasons,
		monitored: false,
		narrator: null
	};
}

describe('groupByMonth', () => {
	it('groups by month and day in the given order', () => {
		const months = groupByMonth([
			hit('a', '2027-03-12'),
			hit('b', '2027-03-12'),
			hit('c', '2027-03-30'),
			hit('d', '2027-04-01'),
			hit('e', '2028-03-12')
		]);

		expect(months.map((month) => [month.key, month.count])).toEqual([
			['2027-03', 3],
			['2027-04', 1],
			['2028-03', 1]
		]);
		expect(months[0].days.map((day) => [day.date, day.items.map((item) => item.asin)])).toEqual([
			['2027-03-12', ['a', 'b']],
			['2027-03-30', ['c']]
		]);
	});

	it('has no months without books', () => {
		expect(groupByMonth([])).toEqual([]);
	});
});

describe('reasons', () => {
	it('counts everything but the best seller list as personal', () => {
		expect(isPersonal(hit('a', '2027-03-12', ['bestseller']))).toBe(false);
		expect(isPersonal(hit('a', '2027-03-12', ['series', 'bestseller']))).toBe(true);
		expect(isPersonal(hit('a', '2027-03-12', ['requested']))).toBe(true);
	});

	it('leaves the reasons to the buttons that show them already', () => {
		expect(
			shownReasons(hit('a', '2027-03-12', ['requested', 'watchlist', 'series', 'bestseller']))
		).toEqual(['series', 'bestseller']);
	});
});

describe('labels', () => {
	it('names months and days in the language of the page', () => {
		expect(monthLabel('2027-03', 'de')).toBe('März 2027');
		expect(monthLabel('2027-03', 'en')).toBe('March 2027');
		expect(weekdayLabel('2027-03-12', 'de')).toBe('Fr');
		expect(weekdayLabel('2027-03-12', 'en')).toBe('Fri');
		expect(fullDayLabel('2027-03-12', 'de')).toBe('Freitag, 12. März 2027');
	});
});
