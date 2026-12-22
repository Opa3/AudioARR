import { describe, expect, it } from 'vitest';
import { durationParts, formatBytes, formatPercent, formatRelative, formatShare } from './format';

describe('durationParts', () => {
	it('shows seconds for short durations', () => {
		expect(durationParts(42)).toEqual([{ key: 'duration.seconds', count: 42 }]);
	});

	it('shows the two most significant units', () => {
		expect(durationParts(3725)).toEqual([
			{ key: 'duration.hours', count: 1 },
			{ key: 'duration.minutes', count: 2 }
		]);
		expect(durationParts(90061)).toEqual([
			{ key: 'duration.days', count: 1 },
			{ key: 'duration.hours', count: 1 }
		]);
	});

	it('omits a zero second unit', () => {
		expect(durationParts(3600)).toEqual([{ key: 'duration.hours', count: 1 }]);
	});

	it('handles zero and negative input', () => {
		expect(durationParts(0)).toEqual([{ key: 'duration.seconds', count: 0 }]);
		expect(durationParts(-5)).toEqual([{ key: 'duration.seconds', count: 0 }]);
	});
});

describe('formatBytes', () => {
	it('steps by 1024 and keeps sensible decimals', () => {
		expect(formatBytes(512, 'en')).toBe('512 byte');
		expect(formatBytes(1536, 'en')).toBe('1.5 kB');
		expect(formatBytes(734003200, 'en')).toBe('700 MB');
		expect(formatBytes(1.25 * 1024 ** 3, 'de')).toBe('1,25\u00a0GB');
	});

	it('treats negative sizes as zero', () => {
		expect(formatBytes(-1, 'en')).toBe('0 byte');
	});
});

describe('formatRelative', () => {
	const now = new Date('2026-11-18T12:00:00Z');

	it('picks the largest fitting unit', () => {
		expect(formatRelative('2026-11-18T11:55:00Z', 'en', now)).toBe('5 minutes ago');
		expect(formatRelative('2026-11-18T09:00:00Z', 'de', now)).toBe('vor 3 Stunden');
		expect(formatRelative('2026-11-17T12:00:00Z', 'en', now)).toBe('yesterday');
	});
});

describe('formatPercent', () => {
	it('clamps to 0..100 %', () => {
		expect(formatPercent(0.404, 'en')).toBe('40%');
		expect(formatPercent(1.2, 'en')).toBe('100%');
	});
});

describe('formatShare', () => {
	it('has one decimal below 10 %', () => {
		expect(formatShare(0.1294, 'en')).toBe('13%');
		expect(formatShare(0.0996, 'en')).toBe('10%');
		expect(formatShare(0.0321, 'en')).toBe('3.2%');
		expect(formatShare(0.0321, 'de')).toBe('3,2\u00a0%');
	});

	it('tells nothing from almost nothing', () => {
		expect(formatShare(0, 'en')).toBe('0%');
		expect(formatShare(0.0001, 'en')).toBe('< 0.1%');
	});
});
