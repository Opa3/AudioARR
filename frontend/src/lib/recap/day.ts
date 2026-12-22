import type { Locale, MessageKey, Params } from '#lib/i18n/translate.ts';
import { calendarDay, type CalendarDay } from '#lib/mine/arrival.ts';

/*
 * The days of "Seit deinem letzten Besuch" (prototype-spec §4.3, §10.3, §10.4): the last visit
 * beside the heading of the circles and in the head of the story ("Freitag"), the heading of the
 * summary ("Das war alles seit Freitag.") and since when a book that arrived is in Audiobookshelf.
 * By the calendar days of the person's time zone, as the ready cards of "Meine Hörbücher"
 * (`calendarDay`): "Heute" and "Gestern", the weekday within the last six days, else the date.
 */

type Translate = (key: MessageKey, params?: Params) => string;

export interface DayOptions {
	locale: Locale;
	translate: Translate;
	/** The person's time zone; the browser's when left out. */
	timeZone?: string;
}

function dayOf(instant: string, now: Date | number, options: DayOptions): CalendarDay | null {
	return calendarDay(instant, now, { locale: options.locale, timeZone: options.timeZone });
}

/** The last visit: "Heute", "Gestern", "Freitag", "3. November"; '' for a time that cannot be read. */
export function visitDay(since: string, now: Date | number, options: DayOptions): string {
	const day = dayOf(since, now, options);
	if (day === null) return '';
	switch (day.kind) {
		case 'today':
			return options.translate('recap.day.today');
		case 'yesterday':
			return options.translate('recap.day.yesterday');
		default:
			return day.name;
	}
}

/** The heading of the summary: "Das war alles seit Freitag." */
export function summaryTitle(since: string, now: Date | number, options: DayOptions): string {
	const { translate } = options;
	const day = dayOf(since, now, options);
	switch (day?.kind) {
		case undefined:
			return translate('recap.summary.plain');
		case 'today':
			return translate('recap.summary.today');
		case 'yesterday':
			return translate('recap.summary.yesterday');
		case 'weekday':
			return translate('recap.summary.on', { day: day.name });
		case 'date':
			return translate('recap.summary.since', { date: day.name });
	}
}

/** The card of a book that arrived: "Seit heute in Audiobookshelf. Viel Spaß beim Hören." */
export function readyText(occurredAt: string, now: Date | number, options: DayOptions): string {
	const { translate } = options;
	const day = dayOf(occurredAt, now, options);
	switch (day?.kind) {
		case undefined:
			return translate('recap.ready.plain');
		case 'today':
			return translate('recap.ready.today');
		case 'yesterday':
			return translate('recap.ready.yesterday');
		case 'weekday':
			return translate('recap.ready.on', { day: day.name });
		case 'date':
			return translate('recap.ready.since', { date: day.name });
	}
}
