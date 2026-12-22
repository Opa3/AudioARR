import type { Language } from '#lib/api/catalog.ts';
import type { FallbackChoice, Me } from '#lib/api/users.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

/**
 * The own languages for audiobooks: the preferred one (discover and search start with it) and
 * the one own wishes fall back to (docs/wuensche.md#ausweichsprache). Set in the introduction
 * and in the profile.
 */

/** The languages AudioARR manages, in the order they are offered. */
export const bookLanguages: readonly Language[] = ['de', 'en'];

/**
 * What `me` looks like once `preferred` is the own preferred language, to show the choice at
 * once. The rule is the server's (`set_own_languages`): a fallback language the person chose
 * themselves swaps places with it, the general one just no longer applies. The answer of
 * `updateMe` has the last word.
 */
export function withPreferred(me: Me, preferred: Language): Me {
	if (preferred === me.default_language) return me;
	const own = me.own_fallback_language ?? null;
	if (own === preferred) {
		return {
			...me,
			default_language: preferred,
			own_language: preferred,
			fallback_language: me.default_language,
			own_fallback_language: me.default_language
		};
	}
	return {
		...me,
		default_language: preferred,
		own_language: preferred,
		fallback_language: me.fallback_language === preferred ? null : (me.fallback_language ?? null)
	};
}

/**
 * Both languages as one choice, the way the profile of the request app offers them: "Deutsch,
 * sonst Englisch" is `de-en`, "Nur Deutsch" `de-none`.
 */
export type LanguagePair = 'de-en' | 'de-none' | 'en-de' | 'en-none';

/** What the profile offers. "Nur Englisch" only shows while it is what applies. */
export const languagePairs: readonly LanguagePair[] = ['de-en', 'de-none', 'en-de'];

/** How the request app names a pair, in the profile and in the introduction. */
export const pairLabels: Record<LanguagePair, MessageKey> = {
	'de-en': 'portal.languages.deEn',
	'de-none': 'portal.languages.de',
	'en-de': 'portal.languages.enDe',
	'en-none': 'portal.languages.en'
};

/** The two languages of a pair. */
export function pairLanguages(pair: LanguagePair): {
	preferred: Language;
	fallback: FallbackChoice;
} {
	const [preferred, fallback] = pair.split('-') as [Language, FallbackChoice];
	return { preferred, fallback };
}

/** The pair that applies to `me` now. */
export function pairOf(me: Me): LanguagePair {
	const fallback = me.fallback_language ?? 'none';
	const other = fallback === me.default_language ? 'none' : fallback;
	return `${me.default_language}-${other}` as LanguagePair;
}

/** The pairs to offer to `me`: the three, and the one that applies if it is none of them. */
export function pairChoices(me: Me | null): LanguagePair[] {
	const current = me ? pairOf(me) : null;
	return current && !languagePairs.includes(current)
		? [...languagePairs, current]
		: [...languagePairs];
}

/** What `me` looks like once both languages are those of `pair` (both sent at once). */
export function withPair(me: Me, pair: LanguagePair): Me {
	const { preferred, fallback } = pairLanguages(pair);
	return {
		...me,
		default_language: preferred,
		own_language: preferred,
		fallback_language: fallback === 'none' || fallback === preferred ? null : fallback,
		own_fallback_language: fallback
	};
}
