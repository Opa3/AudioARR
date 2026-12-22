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
