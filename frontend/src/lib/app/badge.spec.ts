import { describe, expect, it } from 'vitest';
import { badgeCount } from './badge.ts';

describe('the badge on "Meine Hörbücher"', () => {
	it('counts the questions to the person and what arrived since they last looked', () => {
		expect(badgeCount({ questions: 2, fresh: 1 })).toBe(3);
		expect(badgeCount({ questions: 0, fresh: 4 })).toBe(4);
		expect(badgeCount({ questions: 1, fresh: 0 })).toBe(1);
	});

	it('leaves out open requests: only what needs a look counts', () => {
		const summary = { open: 7, questions: 0, fresh: 0 };
		expect(badgeCount(summary)).toBe(0);
	});

	it('shows nothing before the numbers are there, and never less than nothing', () => {
		expect(badgeCount(null)).toBe(0);
		expect(badgeCount({ questions: -1, fresh: 0 })).toBe(0);
	});
});
