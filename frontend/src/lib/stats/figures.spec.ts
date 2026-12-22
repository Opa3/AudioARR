import { describe, expect, it } from 'vitest';
import {
	diskTone,
	formatCount,
	formatHours,
	formatRatio,
	fraction,
	monthLong,
	monthShort,
	niceCeiling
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
