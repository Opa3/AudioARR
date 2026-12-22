import { describe, expect, it } from 'vitest';
import { detectLocale, dictionaries, isLocale, translate } from './translate';

describe('translate', () => {
	it('returns the message in the requested language', () => {
		expect(translate('de', 'nav.library')).toBe('Bibliothek');
		expect(translate('en', 'nav.library')).toBe('Library');
	});

	it('fills in parameters', () => {
		expect(translate('en', 'error.http', { status: 503 })).toBe('The request failed (HTTP 503).');
	});

	it('keeps placeholders without a value visible', () => {
		expect(translate('de', 'common.comingWith')).toBe('Kommt mit Meilenstein {milestone}.');
	});
});

describe('dictionaries', () => {
	it('define the same keys in every language', () => {
		expect(Object.keys(dictionaries.en).sort()).toEqual(Object.keys(dictionaries.de).sort());
	});

	it('use the same placeholders in every language', () => {
		const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
		for (const key of Object.keys(dictionaries.de) as (keyof typeof dictionaries.de)[]) {
			expect(placeholders(dictionaries.en[key]), key).toEqual(placeholders(dictionaries.de[key]));
		}
	});
});

describe('detectLocale', () => {
	it('uses the first supported language', () => {
		expect(detectLocale(['fr-FR', 'de-AT', 'en'])).toBe('de');
	});

	it('falls back to English', () => {
		expect(detectLocale(['fr', 'es'])).toBe('en');
		expect(detectLocale([])).toBe('en');
	});
});

describe('isLocale', () => {
	it('accepts only supported languages', () => {
		expect(isLocale('de')).toBe(true);
		expect(isLocale('fr')).toBe(false);
		expect(isLocale(null)).toBe(false);
	});
});
