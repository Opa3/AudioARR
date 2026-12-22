import { describe, expect, it } from 'vitest';
import { translate } from '#lib/i18n/translate.ts';
import type { ListItemState } from '#lib/api/lists.ts';
import { itemStateDot, stateLabel } from './labels.ts';

describe('stateLabel', () => {
	it('keeps the words of the admin area there', () => {
		expect(translate('de', stateLabel('wished'))).toBe('War schon gewünscht');
		expect(translate('de', stateLabel('wished', 'admin'))).toBe('War schon gewünscht');
	});

	it('says "angefragt" in the request app, never "gewünscht"', () => {
		expect(translate('de', stateLabel('wished', 'app'))).toBe('War schon angefragt');
		expect(translate('en', stateLabel('wished', 'app'))).toBe('Already requested');
		expect(translate('de', stateLabel('requested', 'app'))).toBe('Angefragt');
	});
});

describe('itemStateDot', () => {
	const states = Object.keys(itemStateDot) as ListItemState[];
	const withDot = (dot: string) => states.filter((state) => itemStateDot[state] === dot).sort();

	it('is green only for a book that is there, as "Bereit zum Hören"', () => {
		expect(withDot('ok')).toEqual(['owned']);
	});

	it('is blue for what was asked for or waits, amber only where the person has to pick', () => {
		expect(withDot('info')).toEqual(['pending', 'requested', 'watched', 'wished']);
		expect(withDot('warn')).toEqual(['unmatched']);
	});

	it('is grey for the rest, never red', () => {
		expect(withDot('faint')).toEqual(['failed', 'ignored', 'limit', 'not_allowed', 'skipped']);
		expect(states).toHaveLength(11);
	});
});
