import { readStored, writeStored } from '#lib/storage.ts';
import {
	detectLocale,
	isLocale,
	translate,
	type Locale,
	type MessageKey,
	type Params
} from './translate';

export { hasMessage, localeNames, locales, type Locale, type MessageKey } from './translate';

const STORAGE_KEY = 'audioarr.locale';

function initialLocale(): Locale {
	const stored = readStored(STORAGE_KEY);
	if (isLocale(stored)) return stored;
	return detectLocale(typeof navigator === 'undefined' ? [] : navigator.languages);
}

let current = $state<Locale>(initialLocale());

/** Told about every choice made here (`adopt` is not one): the account keeps it. */
let onChosen: ((value: Locale) => void) | null = null;

export const i18n = {
	get locale(): Locale {
		return current;
	},
	set locale(value: Locale) {
		current = value;
		writeStored(STORAGE_KEY, value);
		onChosen?.(value);
	},
	/** What was chosen, `null`: nothing yet (the browser's language applies). */
	get chosen(): Locale | null {
		const stored = readStored(STORAGE_KEY);
		return isLocale(stored) ? stored : null;
	},
	/** The choice the account has: shown and kept here like one made here, but not told on. */
	adopt(value: Locale): void {
		current = value;
		writeStored(STORAGE_KEY, value);
	},
	/** `listener` hears of every choice made here. */
	onChosen(listener: (value: Locale) => void): void {
		onChosen = listener;
	}
};

/** Translate a message. Reactive: templates update when the language changes. */
export function t(key: MessageKey, params?: Params): string {
	return translate(current, key, params);
}
