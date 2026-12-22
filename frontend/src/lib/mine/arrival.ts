import type { Locale, MessageKey, Params } from '#lib/i18n/translate.ts';

/*
 * The line under the title of a card in "Bereit zum Hören" (prototype-spec §8, "Seit heute
 * Morgen da"; docs/oberflaeche.md#request-app-nutzer): since when the book is here, by the
 * calendar days of the person's time zone. Only where AudioARR knows when it arrived
 * (`WishOut.fulfilled_at`); without that no line, as a wrong day is worse than none. The same
 * calendar days name the last visit and the arrivals of "Seit deinem letzten Besuch"
 * (`calendarDay`, `lib/recap/day.ts`).
 */

type Translate = (key: MessageKey, params?: Params) => string;

const DAY_MS = 24 * 60 * 60 * 1000;
/** Up to this many days back the line names the weekday; further back the date. */
const WEEKDAY_DAYS = 6;

export interface ArrivalOptions {
	locale: Locale;
	translate: Translate;
	/** The person's time zone; the browser's when left out. */
	timeZone?: string;
}

/** The calendar day of `instant` in `timeZone`, counted in days since 1970. */
function dayOf(instant: Date, timeZone: string | undefined): { day: number; year: number } {
	const parts = new Intl.DateTimeFormat('en-US', {
		timeZone,
		year: 'numeric',
		month: 'numeric',
		day: 'numeric'
	}).formatToParts(instant);
	const part = (type: Intl.DateTimeFormatPartTypes): number =>
		Number(parts.find((found) => found.type === type)?.value);
	const year = part('year');
	return { day: Math.round(Date.UTC(year, part('month') - 1, part('day')) / DAY_MS), year };
}

/** Day names and dates in the person's language; English as in "3 November". */
function dateLocale(locale: Locale): string {
	return locale === 'en' ? 'en-GB' : locale;
}

export type CalendarDayKind = 'today' | 'yesterday' | 'weekday' | 'date';

/** A day as the person reads it, counted by the calendar of their time zone. */
export interface CalendarDay {
	kind: CalendarDayKind;
	/**
	 * The weekday ("Montag", "Monday") within the last six days, else the date ("3. November",
	 * "3 November", with the year when it was another one); '' for today and yesterday.
	 */
	name: string;
}

/**
 * The calendar day of `instant`, seen from `now` in the person's time zone: today (also for a
 * time a little ahead of the clock), yesterday, a weekday up to six days back, else the date.
 * Null without a time, or with one that cannot be read.
 */
export function calendarDay(
	instant: string | null | undefined,
	now: Date | number,
	{ locale, timeZone }: Pick<ArrivalOptions, 'locale' | 'timeZone'>
): CalendarDay | null {
	if (!instant) return null;
	const at = new Date(instant);
	if (Number.isNaN(at.getTime())) return null;
	const then = dayOf(at, timeZone);
	const today = dayOf(new Date(now), timeZone);
	const days = today.day - then.day;
	// A clock a little ahead of the person's: it came today.
	if (days <= 0) return { kind: 'today', name: '' };
	if (days === 1) return { kind: 'yesterday', name: '' };
	const named = dateLocale(locale);
	if (days <= WEEKDAY_DAYS) {
		const name = new Intl.DateTimeFormat(named, { weekday: 'long', timeZone }).format(at);
		return { kind: 'weekday', name };
	}
	const name = new Intl.DateTimeFormat(named, {
		day: 'numeric',
		month: 'long',
		year: then.year === today.year ? undefined : 'numeric',
		timeZone
	}).format(at);
	return { kind: 'date', name };
}

/**
 * "Seit heute da", "Seit gestern da", "Seit Montag da" within the last six days, else "Seit
 * 3. November da" (with the year when it was another one); in English "Here since today" and so
 * on. Null without a time of arrival.
 */
export function arrivalLine(
	fulfilledAt: string | null | undefined,
	now: Date | number,
	{ locale, translate, timeZone }: ArrivalOptions
): string | null {
	const day = calendarDay(fulfilledAt, now, { locale, timeZone });
	switch (day?.kind) {
		case undefined:
			return null;
		case 'today':
			return translate('portal.mine.arrivedToday');
		case 'yesterday':
			return translate('portal.mine.arrivedYesterday');
		case 'weekday':
			return translate('portal.mine.arrivedOn', { day: day.name });
		case 'date':
			return translate('portal.mine.arrivedSince', { date: day.name });
	}
}
