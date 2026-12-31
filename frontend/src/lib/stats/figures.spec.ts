import { describe, expect, it } from 'vitest';
import {
	byteCeiling,
	diskTone,
	forecast,
	formatCount,
	formatHours,
	formatRatio,
	fraction,
	monthLong,
	monthShort,
	niceCeiling,
	ratioOf
} from './figures';

describe('numbers', () => {
	it('groups whole numbers by locale', () => {
		expect(formatCount(12345, 'de')).toBe('12.345');
		expect(formatCount(12345, 'en')).toBe('12,345');
	});

	it('shows hours with one decimal only below ten', () => {
		expect(formatHours(5400, 'de')).toBe('1,5');
		expect(formatHours(36000 * 12.4, 'en')).toBe('124');
		expect(formatHours(-1, 'en')).toBe('0');
	});

	it('shows ratios with two decimals', () => {
		expect(formatRatio(1, 'de')).toBe('1,00');
		expect(formatRatio(0.456, 'en')).toBe('0.46');
	});
});

describe('months', () => {
	it('names the month without moving it through the time zone', () => {
		expect(monthShort('2026-01', 'en')).toBe('Jan');
		expect(monthLong('2026-11', 'de')).toBe('November 2026');
		expect(monthLong('2025-12', 'en')).toBe('December 2025');
	});
});

describe('scales', () => {
	it('rounds the top of a scale up to 1, 2 or 5 times a power of ten', () => {
		expect(niceCeiling(0)).toBe(0);
		expect(niceCeiling(1)).toBe(1);
		expect(niceCeiling(3)).toBe(5);
		expect(niceCeiling(7)).toBe(10);
		expect(niceCeiling(12)).toBe(20);
		expect(niceCeiling(480)).toBe(500);
		expect(niceCeiling(0.3)).toBe(0.5);
	});

	it('keeps fractions between zero and one', () => {
		expect(fraction(5, 10)).toBe(0.5);
		expect(fraction(15, 10)).toBe(1);
		expect(fraction(5, 0)).toBe(0);
	});

	it('warns before a disk is full', () => {
		expect(diskTone(50, 100)).toBe('ok');
		expect(diskTone(90, 100)).toBe('warn');
		expect(diskTone(99, 100)).toBe('danger');
		expect(diskTone(0, 0)).toBe('ok');
	});
});

describe('byteCeiling', () => {
	const GB = 1024 ** 3;

	it('rounds up in the unit the value is shown in', () => {
		expect(byteCeiling(1.3 * GB)).toBe(2 * GB);
		expect(byteCeiling(25.2 * GB)).toBe(30 * GB);
		expect(byteCeiling(340 * GB)).toBe(400 * GB);
		expect(byteCeiling(900 * GB)).toBe(1000 * GB);
		expect(byteCeiling(0)).toBe(0);
	});
});

describe('forecast', () => {
	const GB = 1024 ** 3;
	const trend = (growth: number | null, days: number | null = null) =>
		forecast({ growth_bytes_per_week: growth, days_until_full: days });

	it('says nothing before there are enough days', () => {
		expect(trend(null)).toEqual({ kind: 'measuring' });
	});

	it('calls a small change no change', () => {
		expect(trend(5 * 1024 ** 2, 900_000)).toEqual({ kind: 'steady' });
		expect(trend(-5 * 1024 ** 2)).toEqual({ kind: 'steady' });
	});

	it('knows a disk that gets emptier', () => {
		expect(trend(-12 * GB)).toEqual({ kind: 'shrinking', perWeek: 12 * GB });
	});

	it('counts the days only within a year', () => {
		expect(trend(45 * GB, 11)).toEqual({ kind: 'growing', perWeek: 45 * GB, days: 11 });
		expect(trend(45 * GB, 900)).toEqual({ kind: 'growing', perWeek: 45 * GB, days: null });
	});
});

describe('ratioOf', () => {
	it('is what was sent for each byte received', () => {
		expect(ratioOf({ downloaded_bytes: 900, uploaded_bytes: 1440 })).toBeCloseTo(1.6);
		expect(ratioOf({ downloaded_bytes: 0, uploaded_bytes: 10 })).toBeNull();
	});
});
