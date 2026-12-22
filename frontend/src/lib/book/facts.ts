import type { CatalogHit } from '#lib/api/catalog.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';

/*
 * The facts of a book on its stage, in words (portal prototype "Buch als Bühne"): the pills
 * under the names ("11 Std.", "Deutsch", "Ungekürzt") and, from 900px, the list beside them
 * ("Länge: 11 Stunden", "Fassung: Ungekürzt, das ganze Buch").
 */

type Translate = (key: MessageKey, params?: Params) => string;

/**
 * How long the book is: whole hours from an hour on, as the prototype says it ("11 Std.",
 * "11 Stunden"), minutes below. `short` for the pills. Null without a length.
 */
export function lengthWords(
	minutes: number | null | undefined,
	translate: Translate,
	short = false
): string | null {
	if (!minutes || minutes <= 0) return null;
	if (minutes < 60) {
		if (short) return translate('portal.book.minutesShort', { count: minutes });
		return minutes === 1
			? translate('portal.book.minutesOne')
			: translate('portal.book.minutes', { count: minutes });
	}
	const hours = Math.round(minutes / 60);
	if (short) return translate('portal.book.hoursShort', { count: hours });
	return hours === 1
		? translate('portal.book.hoursOne')
		: translate('portal.book.hours', { count: hours });
}

/** The pills under the names: length, language, version, and "Hörspiel" for a radio play. */
export function factPills(
	book: Pick<CatalogHit, 'runtime_minutes' | 'language' | 'abridged' | 'kind'>,
	translate: Translate
): string[] {
	const pills = [
		lengthWords(book.runtime_minutes, translate, true),
		book.language ? translate(`settings.language.${book.language}`) : null,
		book.abridged === true
			? translate('portal.book.abridged')
			: book.abridged === false
				? translate('portal.book.unabridgedShort')
				: null,
		// A reading is the rule; a radio play is said.
		book.kind === 'audio_drama' ? translate('edition.kind.audioDrama') : null
	];
	return pills.filter((pill): pill is string => pill !== null);
}

/** The version in the list of facts: "Ungekürzt, das ganze Buch" or "Gekürzt". */
export function versionWords(abridged: boolean | null, translate: Translate): string | null {
	if (abridged === null) return null;
	return translate(abridged ? 'portal.book.abridged' : 'portal.book.unabridged');
}
