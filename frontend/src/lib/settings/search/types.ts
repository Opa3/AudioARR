/**
 * What the search of the settings finds. One entry per page of the settings, per card and per
 * field. The same shape is the contract with the other app (backend:
 * `core/settings_search/index.py`, in Filmarr the same module).
 */
export type EntryKind = 'tab' | 'card' | 'field';

export interface SearchEntry {
	/** Unique in the index: `qbittorrent.category`, `card:<anchor>`, `tab:<path>`. */
	id: string;
	kind: EntryKind;
	/** The page of the settings it is on, as a person reads it ("Verbindungen"). */
	tab: string;
	/** The card it is in ("qBittorrent"); empty for a page or a card. */
	group: string;
	/** What it is called: the name of the field, the heading of the card, the page. */
	label: string;
	/** The help under it. */
	text: string;
	/** Words that find it though they are not shown: the choices of a selection. */
	keywords: string;
	/** Where it is, with the anchor of the field: `/settings/connections#qbittorrent-category`. */
	path: string;
}

/** An entry of the other app: the same, with the address where a click leads. */
export interface OtherEntry extends SearchEntry {
	href: string;
}
