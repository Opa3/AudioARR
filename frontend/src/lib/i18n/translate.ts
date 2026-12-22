import { de } from './messages/de';
import { en } from './messages/en';

export type MessageKey = keyof typeof de;
export type Messages = Record<MessageKey, string>;
export type Params = Record<string, string | number>;

export const locales = ['de', 'en'] as const;
export type Locale = (typeof locales)[number];

export const localeNames: Record<Locale, string> = { de: 'Deutsch', en: 'English' };

export const dictionaries: Record<Locale, Messages> = { de, en };

export function isLocale(value: unknown): value is Locale {
	return typeof value === 'string' && (locales as readonly string[]).includes(value);
}

/** Pick the UI language from a list of preferred languages (e.g. `navigator.languages`). */
export function detectLocale(preferred: readonly string[]): Locale {
	for (const tag of preferred) {
		const language = tag.toLowerCase().split('-')[0];
		if (isLocale(language)) return language;
	}
	return 'en';
}

/** Whether a key built at runtime (e.g. from an API code) has a message. */
export function hasMessage(key: string): key is MessageKey {
	return key in dictionaries.de;
}

export function translate(locale: Locale, key: MessageKey, params: Params = {}): string {
	const template: string = dictionaries[locale][key] ?? dictionaries.de[key] ?? key;
	return template.replace(/\{(\w+)\}/g, (placeholder, name: string) =>
		name in params ? String(params[name]) : placeholder
	);
}
