import type { Locale } from '#lib/i18n/translate.ts';
import type { OtherEntry } from '#lib/settings/search/types.ts';
import { apiRequest } from './client';

/**
 * The settings of the other app for the search (backend/src/audioarr/api/v1/settings_search.py,
 * docs/einstellungen.md). Admins only.
 */

/** `ok`, `off` (not switched on, the other app was not asked), or why its part is missing. */
export type OtherSettingsState =
	'off' | 'ok' | 'not_set_up' | 'unreachable' | 'refused' | 'outdated' | 'invalid';

export interface OtherSettings {
	enabled: boolean;
	app: 'filmarr';
	/** For the person: "Filmarr". */
	name: string;
	state: OtherSettingsState;
	/** What went wrong, in English, as the connection told it. */
	message: string | null;
	version: string | null;
	/** Its start page. */
	url: string | null;
	entries: OtherEntry[];
}

/** What the settings of the other app hold, in `locale`. */
export function getOtherSettings(locale: Locale): Promise<OtherSettings> {
	return apiRequest<OtherSettings>(`/settings-search/other?lang=${encodeURIComponent(locale)}`);
}
