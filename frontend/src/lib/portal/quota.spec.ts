import { describe, expect, it } from 'vitest';
import type { Quota } from '#lib/api/users.ts';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { quotaSentence } from './quota.ts';

const de = (key: MessageKey, params?: Params) => translate('de', key, params);
const en = (key: MessageKey, params?: Params) => translate('en', key, params);

function quota(
	remaining: number | null,
	limitedBy: Quota['limited_by'],
	nextFreeAt: string | null = null
): Quota {
	return { remaining, limited_by: limitedBy, next_free_at: nextFreeAt };
}

describe('quotaSentence', () => {
	it('stays silent without a limit', () => {
		expect(quotaSentence(quota(null, null), de, 'de')).toBeNull();
		expect(quotaSentence(undefined, de, 'de')).toBeNull();
		expect(quotaSentence(null, de, 'de')).toBeNull();
	});

	it('counts what the week leaves', () => {
		expect(quotaSentence(quota(6, 'week'), de, 'de')).toBe(
			'Du kannst diese Woche noch 6 Hörbücher anfragen.'
		);
		expect(quotaSentence(quota(6, 'week'), en, 'en')).toBe(
			'You can request 6 more audiobooks this week.'
		);
	});

	it('says one for one', () => {
		expect(quotaSentence(quota(1, 'week'), de, 'de')).toBe(
			'Du kannst diese Woche noch ein Hörbuch anfragen.'
		);
		expect(quotaSentence(quota(1, 'open'), de, 'de')).toBe(
			'Du kannst gerade noch ein Hörbuch anfragen.'
		);
	});

	it('says when the week leaves room again', () => {
		const full = quota(0, 'week', '2026-11-26T12:00:00Z');
		expect(quotaSentence(full, de, 'de')).toBe(
			'Du kannst diese Woche keine Hörbücher mehr anfragen. Ab Donnerstag, 26. November geht es wieder.'
		);
		expect(quotaSentence(full, en, 'en')).toBe(
			'You cannot request any more audiobooks this week. You can request again on Thursday, November 26.'
		);
	});

	it('says only that the week is full when the server names no day', () => {
		expect(quotaSentence(quota(0, 'week'), de, 'de')).toBe(
			'Du kannst diese Woche keine Hörbücher mehr anfragen.'
		);
	});

	it('counts the open requests when they are the limit', () => {
		expect(quotaSentence(quota(3, 'open'), de, 'de')).toBe(
			'Du kannst gerade noch 3 Hörbücher anfragen.'
		);
		expect(quotaSentence(quota(3, 'open'), en, 'en')).toBe(
			'You can request 3 more audiobooks right now.'
		);
	});

	it('says it goes on once a requested audiobook arrived', () => {
		expect(quotaSentence(quota(0, 'open'), de, 'de')).toBe(
			'Du kannst gerade keine Hörbücher mehr anfragen. Sobald eins deiner angefragten Hörbücher da ist, geht es weiter.'
		);
		expect(quotaSentence(quota(0, 'open'), en, 'en')).toBe(
			'You cannot request any more audiobooks right now. As soon as one of the audiobooks you requested has arrived, you can request more.'
		);
	});
});
