import { describe, expect, it } from 'vitest';
import type { Me } from '#lib/api/users.ts';
import { pairChoices, pairLanguages, pairOf, withPair, withPreferred } from './languages';

function me(values: Partial<Me> = {}): Me {
	return {
		login: 'mia',
		role: 'user',
		default_language: 'de',
		own_language: null,
		fallback_language: null,
		own_fallback_language: null,
		requires_approval: true,
		limits: { max_open_wishes: null, max_wishes_per_week: null },
		usage: { open_wishes: 0, wishes_this_week: 0 },
		...values
	};
}

describe('withPreferred', () => {
	it('swaps the two when the own fallback language becomes the preferred one', () => {
		const before = me({ fallback_language: 'en', own_fallback_language: 'en' });

		const after = withPreferred(before, 'en');

		expect([after.default_language, after.fallback_language]).toEqual(['en', 'de']);
		expect(after.own_fallback_language).toBe('de');
	});

	it('does not turn the general fallback language around', () => {
		// "German, then English" is the general setting; Mia only says she prefers English.
		const after = withPreferred(me({ fallback_language: 'en' }), 'en');

		expect([after.default_language, after.fallback_language]).toEqual(['en', null]);
		expect(after.own_fallback_language).toBeNull();
	});

	it('keeps "no fallback" as it is', () => {
		const after = withPreferred(me({ own_fallback_language: 'none' }), 'en');

		expect([after.default_language, after.fallback_language]).toEqual(['en', null]);
		expect(after.own_fallback_language).toBe('none');
	});

	it('changes nothing when the language is the preferred one already', () => {
		const before = me({ fallback_language: 'en' });
		expect(withPreferred(before, 'de')).toBe(before);
	});
});

describe('pairOf', () => {
	it('names the two languages that apply', () => {
		expect(pairOf(me({ fallback_language: 'en' }))).toBe('de-en');
		expect(pairOf(me())).toBe('de-none');
		expect(pairOf(me({ default_language: 'en', fallback_language: 'de' }))).toBe('en-de');
		expect(pairOf(me({ default_language: 'en' }))).toBe('en-none');
	});

	it('never falls back to the preferred language itself', () => {
		expect(pairOf(me({ fallback_language: 'de' }))).toBe('de-none');
	});
});

describe('pairLanguages', () => {
	it('splits a pair into what updateMe takes', () => {
		expect(pairLanguages('de-en')).toEqual({ preferred: 'de', fallback: 'en' });
		expect(pairLanguages('de-none')).toEqual({ preferred: 'de', fallback: 'none' });
		expect(pairLanguages('en-de')).toEqual({ preferred: 'en', fallback: 'de' });
		expect(pairLanguages('en-none')).toEqual({ preferred: 'en', fallback: 'none' });
	});
});

describe('pairChoices', () => {
	it('offers three pairs', () => {
		expect(pairChoices(me({ fallback_language: 'en' }))).toEqual(['de-en', 'de-none', 'en-de']);
		expect(pairChoices(null)).toEqual(['de-en', 'de-none', 'en-de']);
	});

	it('adds "English only" while it applies', () => {
		expect(pairChoices(me({ default_language: 'en' }))).toEqual([
			'de-en',
			'de-none',
			'en-de',
			'en-none'
		]);
	});
});

describe('withPair', () => {
	it('sets both languages as the own ones', () => {
		const after = withPair(me({ fallback_language: 'en' }), 'en-de');

		expect([after.default_language, after.fallback_language]).toEqual(['en', 'de']);
		expect([after.own_language, after.own_fallback_language]).toEqual(['en', 'de']);
	});

	it('stores "none" for a single language', () => {
		const after = withPair(me({ fallback_language: 'en' }), 'de-none');

		expect([after.default_language, after.fallback_language]).toEqual(['de', null]);
		expect(after.own_fallback_language).toBe('none');
		expect(pairOf(after)).toBe('de-none');
	});
});
