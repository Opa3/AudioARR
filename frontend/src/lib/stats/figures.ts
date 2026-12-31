// Helpers for the statistics page (UP-22): numbers, months, chart scales.

/** One row of a ranked list (`BarList.svelte`). */
export interface BarRow {
	key: string;
	label: string;
	/** Second line in muted ink, e.g. "3 Bücher · 2 Personen". */
	detail?: string;
	value: number;
	/** The value as text, at the end of the row. */
	display: string;
}

/** Whole numbers with the locale's grouping: 12.345 / 12,345. */
export function formatCount(value: number, locale: string): string {
	return new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(value);
}

/** Hours from seconds: one decimal below ten hours, whole hours above. */
export function formatHours(seconds: number, locale: string): string {
	const hours = Math.max(0, seconds) / 3600;
	return new Intl.NumberFormat(locale, {
		maximumFractionDigits: hours < 10 ? 1 : 0
	}).format(hours);
}

export function formatRatio(value: number, locale: string): string {
	return new Intl.NumberFormat(locale, {
		minimumFractionDigits: 2,
		maximumFractionDigits: 2
	}).format(value);
}

function monthDate(month: string): Date {
	const [year, number] = month.split('-').map(Number);
	// The middle of the month: no time zone moves it into the month next to it.
	return new Date(Date.UTC(year, number - 1, 15));
}

/** `2026-11` → "Nov" for the axis. */
export function monthShort(month: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { month: 'short', timeZone: 'UTC' }).format(
		monthDate(month)
	);
}

/** `2026-11` → "November 2026" for tooltips and tables. */
export function monthLong(month: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, {
		month: 'long',
		year: 'numeric',
		timeZone: 'UTC'
	}).format(monthDate(month));
}

/**
 * The top of a chart's scale: the smallest 1, 2 or 5 times a power of ten that is at least
 * `max`. Zero stays zero (an empty chart).
 */
export function niceCeiling(max: number): number {
	if (!(max > 0)) return 0;
	const power = 10 ** Math.floor(Math.log10(max));
	for (const step of [1, 2, 5, 10]) {
		if (step * power >= max) return step * power;
	}
	return 10 * power;
}

/** Part of the whole, from 0 to 1, for the length of a bar. */
export function fraction(value: number, whole: number): number {
	if (!(whole > 0)) return 0;
	return Math.min(1, Math.max(0, value / whole));
}

export type DiskTone = 'ok' | 'warn' | 'danger';

/** How full a disk is: above 85 % a warning, above 95 % a problem. */
export function diskTone(used: number, total: number): DiskTone {
	const share = fraction(used, total);
	if (share > 0.95) return 'danger';
	if (share > 0.85) return 'warn';
	return 'ok';
}

/** The top of a scale of bytes: a round number in the unit the value is shown in. */
export function byteCeiling(max: number): number {
	if (!(max > 0)) return 0;
	const unit = 1024 ** Math.max(0, Math.floor(Math.log(max) / Math.log(1024)));
	const value = max / unit;
	const power = 10 ** Math.floor(Math.log10(value));
	// Finer than for counts, so that the columns use most of the height; half
	// of every step is still a round number for the line in the middle.
	const step = [1, 2, 3, 4, 5, 6, 8].find((candidate) => candidate * power >= value) ?? 10;
	return step * power * unit;
}

/** `2026-12-07` → "7.12." for the axis. */
export function dayShort(day: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, {
		day: 'numeric',
		month: 'numeric',
		timeZone: 'UTC'
	}).format(new Date(day));
}

/** `2026-12-07` → "7. Dezember 2026" for tooltips and tables. */
export function dayLong(day: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, {
		day: 'numeric',
		month: 'long',
		year: 'numeric',
		timeZone: 'UTC'
	}).format(new Date(day));
}

/** Sent for each byte received; `null` when nothing was received. */
export function ratioOf(moved: {
	downloaded_bytes: number;
	uploaded_bytes: number;
}): number | null {
	return moved.downloaded_bytes > 0 ? moved.uploaded_bytes / moved.downloaded_bytes : null;
}

/** A disk that changes by less in a week is as good as unchanged. */
export const STEADY_BYTES = 100 * 1024 * 1024;

export type Forecast =
	| { kind: 'measuring' }
	| { kind: 'steady' }
	| { kind: 'shrinking'; perWeek: number }
	| { kind: 'growing'; perWeek: number; days: number | null };

/** What to say about a disk's past weeks. `days` is `null` when it is more than a year. */
export function forecast(trend: {
	growth_bytes_per_week: number | null;
	days_until_full: number | null;
}): Forecast {
	const growth = trend.growth_bytes_per_week;
	if (growth === null) return { kind: 'measuring' };
	if (Math.abs(growth) < STEADY_BYTES) return { kind: 'steady' };
	if (growth < 0) return { kind: 'shrinking', perWeek: -growth };
	const days = trend.days_until_full;
	return { kind: 'growing', perWeek: growth, days: days !== null && days <= 365 ? days : null };
}
