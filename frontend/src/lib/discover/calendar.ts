import type { CalendarHit, CalendarReason } from '#lib/api/discover.ts';

/**
 * The release calendar of the request app (docs/entdecken.md#kalender): books by month and
 * day. Days are plain dates (YYYY-MM-DD) and compare as text.
 */

export interface CalendarDay {
	/** YYYY-MM-DD. */
	date: string;
	items: CalendarHit[];
}

export interface CalendarMonth {
	/** YYYY-MM. */
	key: string;
	days: CalendarDay[];
	/** Books in the month. */
	count: number;
}

/** `items` by month and day, in the order they come (the API sorts by release day). */
export function groupByMonth(items: readonly CalendarHit[]): CalendarMonth[] {
	const months: CalendarMonth[] = [];
	for (const item of items) {
		const key = item.release_date.slice(0, 7);
		let month = months.at(-1);
		if (!month || month.key !== key) {
			month = { key, days: [], count: 0 };
			months.push(month);
		}
		let day = month.days.at(-1);
		if (!day || day.date !== item.release_date) {
			day = { date: item.release_date, items: [] };
			month.days.push(day);
		}
		day.items.push(item);
		month.count += 1;
	}
	return months;
}

/** Listed for the person, not only because it sells well. */
export function isPersonal(hit: Pick<CalendarHit, 'reasons'>): boolean {
	return hit.reasons.some((reason) => reason !== 'bestseller');
}

/**
 * The reasons worth a line of text. That it is requested or on the watchlist shows at the
 * buttons of the entry already.
 */
export function shownReasons(hit: Pick<CalendarHit, 'reasons'>): CalendarReason[] {
	return hit.reasons.filter((reason) => reason !== 'requested' && reason !== 'watchlist');
}

/** A plain date as local noon, so no time zone moves it to another day. */
export function dayDate(day: string): Date {
	return new Date(`${day}T12:00:00`);
}

export function monthLabel(month: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric' }).format(
		dayDate(`${month}-01`)
	);
}

export function weekdayLabel(day: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { weekday: 'short' }).format(dayDate(day));
}

export function fullDayLabel(day: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { dateStyle: 'full' }).format(dayDate(day));
}
