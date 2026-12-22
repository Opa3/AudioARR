import { describe, expect, it } from 'vitest';
import { translate } from '#lib/i18n/translate.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';
import { optionLabels } from './options';

const t = (key: MessageKey, params?: Params) => translate('de', key, params);

describe('optionLabels', () => {
	it('says nothing about a wish without rules', () => {
		expect(optionLabels({ language: 'de' }, t)).toEqual([]);
		expect(
			optionLabels(
				{ language: 'de', wanted_version: null, wanted_narrator: null, fallback_language: null },
				t
			)
		).toEqual([]);
	});

	it('names version, narrator and fallback', () => {
		expect(
			optionLabels(
				{
					language: 'de',
					wanted_version: 'unabridged',
					wanted_narrator: 'Helmut Krauss',
					fallback_language: 'en'
				},
				t
			)
		).toEqual(['Nur ungekürzt', 'Sprecher: Helmut Krauss', 'Sonst Englisch']);
	});

	it('names a wish that stays with its language', () => {
		expect(
			optionLabels({ language: 'en', wanted_version: 'abridged', fallback_language: 'none' }, t)
		).toEqual(['Nur gekürzt', 'Nur Englisch']);
	});

	it('leaves out a fallback to the language of the wish itself', () => {
		expect(optionLabels({ language: 'en', fallback_language: 'en' }, t)).toEqual([]);
	});
});
