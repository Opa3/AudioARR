import { describe, expect, it } from 'vitest';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { factPills, lengthWords, versionWords } from './facts.ts';

const de = (key: MessageKey, params?: Params) => translate('de', key, params);
const en = (key: MessageKey, params?: Params) => translate('en', key, params);

describe('lengthWords', () => {
	it('says whole hours from an hour on, as the pills and the list say them', () => {
		expect(lengthWords(653, de, true)).toBe('11 Std.');
		expect(lengthWords(653, de)).toBe('11 Stunden');
		expect(lengthWords(80, de)).toBe('1 Stunde');
		expect(lengthWords(653, en, true)).toBe('11 hr');
		expect(lengthWords(95, en)).toBe('2 hours');
	});

	it('says minutes below an hour, and nothing without a length', () => {
		expect(lengthWords(42, de, true)).toBe('42 Min.');
		expect(lengthWords(42, de)).toBe('42 Minuten');
		expect(lengthWords(1, en)).toBe('1 minute');
		expect(lengthWords(null, de)).toBeNull();
		expect(lengthWords(0, de, true)).toBeNull();
	});
});

describe('factPills', () => {
	it('says length, language and version in words', () => {
		expect(
			factPills({ runtime_minutes: 653, language: 'de', abridged: false, kind: 'reading' }, de)
		).toEqual(['11 Std.', 'Deutsch', 'Ungekürzt']);
		expect(
			factPills({ runtime_minutes: 300, language: 'en', abridged: true, kind: null }, en)
		).toEqual(['5 hr', 'English', 'Abridged']);
	});

	it('says a radio play, and leaves out what Audible does not know', () => {
		expect(
			factPills({ runtime_minutes: null, language: null, abridged: null, kind: 'audio_drama' }, de)
		).toEqual(['Hörspiel']);
	});
});

describe('versionWords', () => {
	it('says the whole book for an unabridged one', () => {
		expect(versionWords(false, de)).toBe('Ungekürzt, das ganze Buch');
		expect(versionWords(true, de)).toBe('Gekürzt');
		expect(versionWords(null, de)).toBeNull();
	});
});
