import { describe, expect, it } from 'vitest';
import { translate, type MessageKey } from '#lib/i18n/translate.ts';
import { thankYou } from './thanks.ts';

describe('thankYou', () => {
	it('puts "Danke!" before the thanks of the answer', () => {
		expect(thankYou('Wir nehmen die gekürzte Fassung.', 'Danke!')).toEqual({
			lead: 'Danke!',
			text: 'Wir nehmen die gekürzte Fassung.'
		});
		expect(thankYou('Kept in mind.', 'Thank you!').lead).toBe('Thank you!');
	});

	it('does not thank twice where the thanks start with it', () => {
		for (const [lang, lead] of [
			['de', 'Danke!'],
			['en', 'Thank you!']
		] as const) {
			for (const key of [
				'questions.own_question.thanksYes',
				'questions.own_question.thanksNo'
			] as MessageKey[]) {
				const text = translate(lang, key);
				expect(thankYou(text, lead), `${lang} ${key}`).toEqual({ lead: null, text });
			}
		}
	});

	it('keeps the lead for every other thanks of the questions', () => {
		for (const reason of ['abridged_only', 'not_released', 'in_library', 'not_possible']) {
			for (const part of ['thanksYes', 'thanksNo']) {
				const key = `questions.${reason}.${part}` as MessageKey;
				expect(thankYou(translate('de', key), 'Danke!').lead, key).toBe('Danke!');
				expect(thankYou(translate('en', key), 'Thank you!').lead, key).toBe('Thank you!');
			}
		}
	});
});
