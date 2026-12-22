import type { Language } from '#lib/api/catalog.ts';
import type { NewWish, WishOptions } from '#lib/api/wishes.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

/*
 * The fold "Sprache und Fassung wählen" under the light button of a book (portal prototype): the
 * language, the version and a message to the admin, all optional. It starts from what a request
 * without choices does anyway, and sends only what was changed, so that a request without a
 * choice stays a request without one (docs/wuensche.md#vorgaben-zur-anfrage). The request app
 * offers neither "genau diese Ausgabe" nor a narrator (vertrag §6.12): admins keep those.
 */

/** As long as the backend takes a note (`NOTE_MAX_LENGTH` in api/v1/wishes.py). */
export const NOTE_MAX_LENGTH = 500;

/** The language of the edition shown, with the other one as a fallback or alone. */
export type FoldLanguage = 'fallback' | 'only';

/** "Egal" (the quality profile decides) or "Nur ungekürzt". */
export type FoldVersion = 'any' | 'unabridged';

export interface Fold {
	language: FoldLanguage;
	version: FoldVersion;
	note: string;
}

/** What the fold needs to know of the book. */
export interface FoldBook {
	/** Language of the edition shown; null: Audible names none, so there is nothing to choose. */
	language: Language | null;
	/**
	 * What a request of this person for this book falls back to without a choice: the book
	 * page's `fallback_language` (their fallback when the book is in their preferred language).
	 */
	fallback: Language | null;
}

function otherLanguage(language: Language): Language {
	return language === 'de' ? 'en' : 'de';
}

const LANGUAGE_CHOICES: Record<Language, { value: FoldLanguage; label: MessageKey }[]> = {
	de: [
		{ value: 'fallback', label: 'portal.languages.deEn' },
		{ value: 'only', label: 'portal.languages.de' }
	],
	en: [
		{ value: 'fallback', label: 'portal.languages.enDe' },
		{ value: 'only', label: 'portal.languages.en' }
	]
};

/**
 * The two choices that fit the edition shown: "Deutsch, sonst Englisch" and "Nur Deutsch", or
 * "Englisch, sonst Deutsch" and "Nur Englisch". Another language is another edition, opened
 * from the book. None without a language.
 */
export function languageChoices(
	language: Language | null
): readonly { value: FoldLanguage; label: MessageKey }[] {
	return language ? LANGUAGE_CHOICES[language] : [];
}

export const versionChoices: readonly { value: FoldVersion; label: MessageKey }[] = [
	{ value: 'any', label: 'portal.fold.versionAny' },
	{ value: 'unabridged', label: 'portal.fold.versionUnabridged' }
];

/** Does a request without choices fall back to the other language? */
function fallsBack(book: FoldBook): boolean {
	return book.language !== null && book.fallback === otherLanguage(book.language);
}

/** What the fold shows each time a book opens: what a request without choices does. */
export function foldStart(book: FoldBook): Fold {
	return { language: fallsBack(book) ? 'fallback' : 'only', version: 'any', note: '' };
}

/** What the request says beyond the book: only what differs from `foldStart`. */
export function foldOptions(fold: Fold, book: FoldBook): WishOptions {
	const options: WishOptions = {};
	if (book.language !== null) {
		const wanted = fold.language === 'fallback';
		if (wanted !== fallsBack(book)) {
			options.fallback_language = wanted ? otherLanguage(book.language) : 'none';
		}
	}
	if (fold.version === 'unabridged') options.wanted_version = 'unabridged';
	const note = fold.note.trim().slice(0, NOTE_MAX_LENGTH);
	if (note) options.note = note;
	return options;
}

/** The request of "Anfragen" for the edition `asin`, undoable for a moment ("Rückgängig"). */
export function bookRequest(asin: string, fold: Fold, book: FoldBook): NewWish {
	return { edition_asin: asin, undoable: true, ...foldOptions(fold, book) };
}
