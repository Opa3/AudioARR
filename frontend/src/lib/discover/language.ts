import type { Language } from '#lib/api/catalog.ts';
import { getMe } from '#lib/api/users.ts';

/**
 * The language filter of the discover pages (AP-176): `?language=` in the address, else the
 * caller's default from the profile (asked once per page load), else German.
 */

export function languageParam(url: {
	readonly searchParams: { get(name: string): string | null };
}): Language | null {
	const value = url.searchParams.get('language');
	return value === 'de' || value === 'en' ? value : null;
}

let preferred: Promise<Language> | null = null;
const listeners = new Set<(language: Language) => void>();

export function defaultLanguage(): Promise<Language> {
	preferred ??= getMe().then(
		(me) => me.default_language,
		() => {
			preferred = null;
			return 'de' as const;
		}
	);
	return preferred;
}

/**
 * The caller chose another preferred language (introduction, profile): pages opened from now
 * on start with it, and a page that listens (`onDefaultLanguage`) follows at once.
 */
export function setDefaultLanguage(language: Language): void {
	preferred = Promise.resolve(language);
	for (const listener of listeners) listener(language);
}

/** Hear about `setDefaultLanguage`. Returns how to stop listening. */
export function onDefaultLanguage(listener: (language: Language) => void): () => void {
	listeners.add(listener);
	return () => {
		listeners.delete(listener);
	};
}
