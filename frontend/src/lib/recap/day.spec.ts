import { describe, expect, it } from 'vitest';
import { translate, type Locale } from '#lib/i18n/translate.ts';
import { readyText, summaryTitle, visitDay } from './day.ts';

// Thursday, 26 November 2026, 09:30 in Berlin.
const NOW = Date.parse('2026-11-26T08:30:00Z');

function options(locale: Locale = 'de') {
	return {
		locale,
		timeZone: 'Europe/Berlin',
		translate: (key: Parameters<typeof translate>[1], params?: Parameters<typeof translate>[2]) =>
			translate(locale, key, params)
	};
}

describe('the day of the last visit', () => {
	it('says today and yesterday in words', () => {
		expect(visitDay('2026-11-26T06:00:00Z', NOW, options())).toBe('Heute');
		expect(visitDay('2026-11-25T18:00:00Z', NOW, options())).toBe('Gestern');
		expect(visitDay('2026-11-25T18:00:00Z', NOW, options('en'))).toBe('Yesterday');
	});

	it('names the weekday within the last six days, as the prototype’s „Freitag“', () => {
		expect(visitDay('2026-11-20T17:00:00Z', NOW, options())).toBe('Freitag');
		expect(visitDay('2026-11-20T17:00:00Z', NOW, options('en'))).toBe('Friday');
	});

	it('names the date further back', () => {
		expect(visitDay('2026-10-27T08:30:00Z', NOW, options())).toBe('27. Oktober');
		expect(visitDay('2026-10-27T08:30:00Z', NOW, options('en'))).toBe('27 October');
	});

	it('says nothing for a time that cannot be read', () => {
		expect(visitDay('', NOW, options())).toBe('');
	});
});

describe('the heading of the summary', () => {
	it('follows the day of the last visit', () => {
		expect(summaryTitle('2026-11-20T17:00:00Z', NOW, options())).toBe(
			'Das war alles seit Freitag.'
		);
		expect(summaryTitle('2026-11-26T06:00:00Z', NOW, options())).toBe('Das war alles von heute.');
		expect(summaryTitle('2026-11-25T06:00:00Z', NOW, options())).toBe(
			'Das war alles seit gestern.'
		);
		expect(summaryTitle('2026-10-27T08:30:00Z', NOW, options())).toBe(
			'Das war alles seit dem 27. Oktober.'
		);
		expect(summaryTitle('2026-11-20T17:00:00Z', NOW, options('en'))).toBe(
			'That was everything since Friday.'
		);
		expect(summaryTitle('broken', NOW, options())).toBe('Das war alles.');
	});
});

describe('since when a book is in Audiobookshelf', () => {
	it('counts calendar days, as the ready cards do', () => {
		expect(readyText('2026-11-26T05:00:00Z', NOW, options())).toBe(
			'Seit heute in Audiobookshelf. Viel Spaß beim Hören.'
		);
		expect(readyText('2026-11-25T05:00:00Z', NOW, options())).toBe(
			'Seit gestern in Audiobookshelf. Viel Spaß beim Hören.'
		);
		expect(readyText('2026-11-23T05:00:00Z', NOW, options())).toBe(
			'Seit Montag in Audiobookshelf. Viel Spaß beim Hören.'
		);
		expect(readyText('2026-11-03T05:00:00Z', NOW, options())).toBe(
			'Seit dem 3. November in Audiobookshelf. Viel Spaß beim Hören.'
		);
		expect(readyText('2026-11-23T05:00:00Z', NOW, options('en'))).toBe(
			'In Audiobookshelf since Monday. Enjoy listening.'
		);
		expect(readyText('', NOW, options())).toBe('Jetzt in Audiobookshelf. Viel Spaß beim Hören.');
	});
});
