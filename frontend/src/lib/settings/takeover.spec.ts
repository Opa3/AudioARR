import { describe, expect, it } from 'vitest';

import type { TransferRow } from '#lib/api/companion.ts';

import { bySection, count, shown } from './takeover';

const row = (section: string, field: string, status: TransferRow['status']): TransferRow => ({
	section,
	field,
	secret: false,
	status,
	own: null,
	other: null
});

describe('the rows of a group', () => {
	it('are grouped by section in the order they came', () => {
		const rows = [
			row('ntfy', 'url', 'new'),
			row('email', 'host', 'same'),
			row('ntfy', 'topic', 'new')
		];

		expect(bySection(rows).map((entry) => [entry.section, entry.rows.length])).toEqual([
			['ntfy', 2],
			['email', 1]
		]);
	});

	it('are counted by status', () => {
		const rows = [row('a', 'x', 'new'), row('a', 'y', 'new'), row('b', 'z', 'different')];

		expect([count(rows, 'new'), count(rows, 'same'), count(rows, 'different')]).toEqual([2, 0, 1]);
	});
});

describe('a shown value', () => {
	it('is empty for nothing, text for a value and a list for several', () => {
		expect(shown(null)).toBe('');
		expect(shown(undefined)).toBe('');
		expect(shown(587)).toBe('587');
		expect(shown(['gemini', 'openai'])).toBe('gemini, openai');
	});
});
