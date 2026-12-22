import type { MessageKey } from '#lib/i18n/translate.ts';

export interface DurationPart {
	key: MessageKey;
	count: number;
}

/** Split seconds into the two most significant units, e.g. 3725 -> 1 h 2 min. */
export function durationParts(totalSeconds: number): DurationPart[] {
	const seconds = Math.max(0, Math.floor(totalSeconds));
	const units: [MessageKey, number][] = [
		['duration.days', Math.floor(seconds / 86400)],
		['duration.hours', Math.floor((seconds % 86400) / 3600)],
		['duration.minutes', Math.floor((seconds % 3600) / 60)],
		['duration.seconds', seconds % 60]
	];
	const first = units.findIndex(([, count]) => count > 0);
	if (first === -1) return [{ key: 'duration.seconds', count: 0 }];
	return units
		.slice(first, first + 2)
		.filter(([, count], index) => index === 0 || count > 0)
		.map(([key, count]) => ({ key, count }));
}

const BYTE_UNITS = ['byte', 'kilobyte', 'megabyte', 'gigabyte', 'terabyte'] as const;

/** Size with binary steps (1 GB = 1024 MB), as qBittorrent and trackers show it. */
export function formatBytes(bytes: number, locale: string): string {
	let value = Math.max(0, bytes);
	let unit = 0;
	while (value >= 1024 && unit < BYTE_UNITS.length - 1) {
		value /= 1024;
		unit += 1;
	}
	return new Intl.NumberFormat(locale, {
		style: 'unit',
		unit: BYTE_UNITS[unit],
		unitDisplay: 'short',
		maximumFractionDigits: unit >= 3 ? 2 : unit === 0 ? 0 : 1
	}).format(value);
}

export function formatDateTime(iso: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(
		new Date(iso)
	);
}

/**
 * A release day from here on stands for "announced, no day yet": Audible lists planned volumes
 * with 01.01.2200 (`UNKNOWN_DAY_FROM` in backend/src/audioarr/core/types.py). Never shown.
 */
export function isUndated(day: string | null | undefined): boolean {
	return !!day && day >= '2100-01-01';
}

/** The year of a release day, or null without a day. */
export function releaseYear(day: string | null | undefined): string | null {
	return day && !isUndated(day) ? day.slice(0, 4) : null;
}

export function formatDate(iso: string, locale: string): string {
	return new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }).format(new Date(iso));
}

const RELATIVE_STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
	['second', 60],
	['minute', 60],
	['hour', 24],
	['day', 7],
	['week', 4.35],
	['month', 12],
	['year', Number.POSITIVE_INFINITY]
];

/** "vor 5 Minuten" / "5 minutes ago", relative to `now`. */
export function formatRelative(iso: string, locale: string, now: Date = new Date()): string {
	let value = (new Date(iso).getTime() - now.getTime()) / 1000;
	for (const [unit, size] of RELATIVE_STEPS) {
		if (Math.abs(value) < size) {
			return new Intl.RelativeTimeFormat(locale, { numeric: 'auto' }).format(
				Math.round(value),
				unit
			);
		}
		value /= size;
	}
	return formatDate(iso, locale);
}

export function formatPercent(fraction: number, locale: string): string {
	return new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 0 }).format(
		Math.min(1, Math.max(0, fraction))
	);
}

/**
 * A share of a disk, with one decimal below 10 %: audiobooks on a large disk are "0,8 %", not
 * "1 %". Anything above nothing that would round to zero is "< 0,1 %".
 */
export function formatShare(fraction: number, locale: string): string {
	const share = Math.min(1, Math.max(0, fraction));
	const percent = (value: number, digits: number) =>
		new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: digits }).format(
			value
		);
	if (share > 0 && share < 0.0005) return `< ${percent(0.001, 1)}`;
	return percent(share, share < 0.0995 ? 1 : 0);
}
