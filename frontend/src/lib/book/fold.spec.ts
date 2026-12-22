import { describe, expect, it } from 'vitest';
import { translate } from '#lib/i18n/translate.ts';
import {
	bookRequest,
	foldOptions,
	foldStart,
	languageChoices,
	NOTE_MAX_LENGTH,
	versionChoices,
	type Fold,
	type FoldBook
} from './fold.ts';

const german: FoldBook = { language: 'de', fallback: 'en' };
const germanOnly: FoldBook = { language: 'de', fallback: null };
const english: FoldBook = { language: 'en', fallback: 'de' };
const englishOnly: FoldBook = { language: 'en', fallback: null };
const unknown: FoldBook = { language: null, fallback: null };

function fold(changes: Partial<Fold> = {}): Fold {
	return { language: 'only', version: 'any', note: '', ...changes };
}

describe('languageChoices', () => {
	it('offers the two choices that fit the edition shown', () => {
		const words = (book: FoldBook) =>
			languageChoices(book.language).map((choice) => translate('de', choice.label));
		expect(words(german)).toEqual(['Deutsch, sonst Englisch', 'Nur Deutsch']);
		expect(words(english)).toEqual(['Englisch, sonst Deutsch', 'Nur Englisch']);
		expect(languageChoices(null)).toEqual([]);
	});

	it('has the version in two words', () => {
		expect(versionChoices.map((choice) => translate('de', choice.label))).toEqual([
			'Egal',
			'Nur ungekürzt'
		]);
	});
});

describe('foldStart', () => {
	it('starts from what a request without choices does', () => {
		expect(foldStart(german)).toEqual({ language: 'fallback', version: 'any', note: '' });
		expect(foldStart(germanOnly).language).toBe('only');
		expect(foldStart(english).language).toBe('fallback');
		expect(foldStart(englishOnly).language).toBe('only');
		expect(foldStart(unknown).language).toBe('only');
	});

	it('does not take the own language for a fallback', () => {
		expect(foldStart({ language: 'de', fallback: 'de' }).language).toBe('only');
	});
});

describe('foldOptions', () => {
	it('sends nothing when nothing was changed', () => {
		for (const book of [german, germanOnly, english, englishOnly, unknown]) {
			expect(foldOptions(foldStart(book), book)).toEqual({});
		}
	});

	it('sends the language only where it differs', () => {
		expect(foldOptions(fold({ language: 'only' }), german)).toEqual({ fallback_language: 'none' });
		expect(foldOptions(fold({ language: 'fallback' }), germanOnly)).toEqual({
			fallback_language: 'en'
		});
		expect(foldOptions(fold({ language: 'fallback' }), englishOnly)).toEqual({
			fallback_language: 'de'
		});
		expect(foldOptions(fold({ language: 'fallback' }), english)).toEqual({});
	});

	it('has no language to send for an edition without one', () => {
		expect(foldOptions(fold({ language: 'fallback' }), unknown)).toEqual({});
	});

	it('asks for the unabridged version only', () => {
		expect(foldOptions(fold({ version: 'unabridged' }), germanOnly)).toEqual({
			wanted_version: 'unabridged'
		});
		expect(foldOptions(fold({ version: 'any' }), germanOnly)).not.toHaveProperty('wanted_version');
	});

	it('sends the message trimmed, never empty and never too long', () => {
		expect(foldOptions(fold({ note: '  Gern die neue Lesung.  ' }), germanOnly)).toEqual({
			note: 'Gern die neue Lesung.'
		});
		expect(foldOptions(fold({ note: '   ' }), germanOnly)).toEqual({});
		const long = foldOptions(fold({ note: 'x'.repeat(NOTE_MAX_LENGTH + 20) }), germanOnly);
		expect(long.note).toHaveLength(NOTE_MAX_LENGTH);
	});

	it('never offers a pinned edition or a narrator', () => {
		const options = foldOptions(
			fold({ language: 'fallback', version: 'unabridged', note: 'Danke' }),
			germanOnly
		);
		expect(Object.keys(options).sort()).toEqual(['fallback_language', 'note', 'wanted_version']);
	});
});

describe('bookRequest', () => {
	it('asks for the edition shown, undoable', () => {
		expect(bookRequest('B0BOOK0001', foldStart(german), german)).toEqual({
			edition_asin: 'B0BOOK0001',
			undoable: true
		});
	});

	it('carries what the fold changed', () => {
		expect(bookRequest('B0BOOK0001', fold({ version: 'unabridged' }), german)).toEqual({
			edition_asin: 'B0BOOK0001',
			undoable: true,
			fallback_language: 'none',
			wanted_version: 'unabridged'
		});
	});
});
