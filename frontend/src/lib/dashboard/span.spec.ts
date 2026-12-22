import { describe, expect, it } from 'vitest';
import { formatDays } from './span.ts';

describe('formatDays', () => {
	it('puts the unit in the right form', () => {
		expect(formatDays(1, 'de')).toBe('1 Tag');
		expect(formatDays(7, 'de')).toBe('7 Tage');
		expect(formatDays(1, 'en')).toBe('1 day');
		expect(formatDays(7, 'en')).toBe('7 days');
	});
});
