import { apiRequest } from './client';

/**
 * The shared overview of AudioARR and Filmarr (backend/src/audioarr/api/v1/dashboard.py,
 * docs/gesamtuebersicht.md): what is stuck, what loads and what is new, in both apps. Admins
 * only.
 */

export type DashboardApp = 'audioarr' | 'filmarr';

/** What an item is: a book, a film or a series. `null`: it is none of them (a service). */
export type DashboardMedia = 'book' | 'movie' | 'series';

export interface DashboardItem {
	/** Unique in its column. */
	id: string;
	media: DashboardMedia | null;
	/** What it is, as a code the apps word themselves: `approval`, `import_blocked`, ... */
	kind: string;
	title: string;
	/** The author of a book, the year of a film. */
	subtitle: string | null;
	/** One sentence about it, in the language asked for. */
	text: string | null;
	/** 0 to 1 while it loads. */
	progress: number | null;
	/** Since when it waits or loads, or when it arrived. */
	at: string;
	/** Which app it comes from. */
	app: DashboardApp;
	/** Where a click leads: a path of this app, or the address in the other app (`external`). */
	href: string;
	external: boolean;
}

export interface DashboardColumn {
	/** How many there are, also those that are not shown. */
	total: number;
	items: DashboardItem[];
}

/** `ok`, or why the other app's part is missing. */
export type OtherAppState =
	'ok' | 'not_set_up' | 'unreachable' | 'refused' | 'outdated' | 'invalid';

export interface OtherApp {
	app: DashboardApp;
	state: OtherAppState;
	/** What went wrong, in English, as the connection told it. */
	message: string | null;
	version: string | null;
	/** Its start page, for a link. */
	url: string | null;
}

export interface Dashboard {
	enabled: boolean;
	new_days: number;
	stuck: DashboardColumn;
	loading: DashboardColumn;
	recent: DashboardColumn;
	/** Only while the page is switched on. */
	other: OtherApp | null;
}

export const columns = ['stuck', 'loading', 'recent'] as const;
export type ColumnName = (typeof columns)[number];

/** The page. `language` is the one of the sentences in the items. */
export function getDashboard(language: string): Promise<Dashboard> {
	return apiRequest<Dashboard>(`/dashboard?lang=${encodeURIComponent(language)}`);
}
