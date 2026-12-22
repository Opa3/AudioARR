import { describe, expect, it } from 'vitest';
import { translate, type Locale } from '#lib/i18n/translate.ts';
import { arrivalLine, calendarDay } from './arrival.ts';

// Thursday, 26 November 2026, 09:30 in Berlin.
const NOW = Date.parse('2026-11-26T08:30:00Z');

function line(fulfilledAt: string | null, locale: Locale = 'de', timeZone = 'Europe/Berlin') {
	return arrivalLine(fulfilledAt, NOW, {
		locale,
		timeZone,
		translate: (key, params) => translate(locale, key, params)
	});
}

describe('since when a ready book is here', () => {
	it('says today for an arrival since midnight of the person, also this morning', () => {
		expect(line('2026-11-26T05:10:00Z')).toBe('Seit heute da');
		// 00:10 in Berlin, still the evening before in UTC.
		expect(line('2026-11-25T23:10:00Z')).toBe('Seit heute da');
		expect(line('2026-11-26T05:10:00Z', 'en')).toBe('Here since today');
	});

	it('says yesterday for the day before, by the calendar and not by 24 hours', () => {
		// 23:50 in Berlin the day before: under 10 hours ago.
		expect(line('2026-11-25T22:50:00Z')).toBe('Seit gestern da');
		expect(line('2026-11-25T06:00:00Z')).toBe('Seit gestern da');
		expect(line('2026-11-25T06:00:00Z', 'en')).toBe('Here since yesterday');
	});

	it('names the weekday within the last six days', () => {
		expect(line('2026-11-24T12:00:00Z')).toBe('Seit Dienstag da');
		expect(line('2026-11-20T12:00:00Z')).toBe('Seit Freitag da');
		expect(line('2026-11-23T12:00:00Z', 'en')).toBe('Here since Monday');
	});

	it('names the date a week back and further', () => {
		// Seven days: the same weekday as today, so the date.
		expect(line('2026-11-19T12:00:00Z')).toBe('Seit 19. November da');
		expect(line('2026-11-03T12:00:00Z')).toBe('Seit 3. November da');
		expect(line('2026-11-03T12:00:00Z', 'en')).toBe('Here since 3 November');
	});

	it('adds the year when it came in another one', () => {
		expect(line('2025-12-30T12:00:00Z')).toBe('Seit 30. Dezember 2025 da');
		expect(line('2025-12-30T12:00:00Z', 'en')).toBe('Here since 30 December 2025');
	});

	it('counts the days in the time zone of the person', () => {
		// 22:00 UTC on the 25th is the 26th in Tokyo, where it is evening now.
		expect(line('2026-11-25T22:00:00Z', 'de', 'Asia/Tokyo')).toBe('Seit heute da');
		expect(line('2026-11-25T22:00:00Z', 'de', 'America/New_York')).toBe('Seit gestern da');
	});

	it('says today for a time a little ahead of the clock', () => {
		expect(line('2026-11-26T08:31:00Z')).toBe('Seit heute da');
	});

	it('has no line without a time of arrival', () => {
		expect(line(null)).toBeNull();
		expect(line('')).toBeNull();
		expect(line('not a time')).toBeNull();
	});
});

describe('the calendar day of a time', () => {
	const day = (instant: string | null, locale: Locale = 'de') =>
		calendarDay(instant, NOW, { locale, timeZone: 'Europe/Berlin' });

	it('tells today and yesterday without a name', () => {
		expect(day('2026-11-26T05:10:00Z')).toEqual({ kind: 'today', name: '' });
		expect(day('2026-11-25T06:00:00Z')).toEqual({ kind: 'yesterday', name: '' });
	});

	it('names the weekday up to six days back, then the date', () => {
		expect(day('2026-11-20T12:00:00Z')).toEqual({ kind: 'weekday', name: 'Freitag' });
		expect(day('2026-11-20T12:00:00Z', 'en')).toEqual({ kind: 'weekday', name: 'Friday' });
		expect(day('2026-11-19T12:00:00Z')).toEqual({ kind: 'date', name: '19. November' });
		expect(day('2026-11-19T12:00:00Z', 'en')).toEqual({ kind: 'date', name: '19 November' });
		expect(day('2025-12-30T12:00:00Z')).toEqual({ kind: 'date', name: '30. Dezember 2025' });
	});

	it('knows no day without a time that can be read', () => {
		expect(day(null)).toBeNull();
		expect(day('soon')).toBeNull();
	});
});
