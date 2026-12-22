/**
 * The index of the search: every page, card and field of the settings, in one language. The
 * page of the settings searches the index of the language the person reads; the build writes
 * both (`routes/settings-index.json`) for the other app to read.
 */
import { translate, type Locale, type MessageKey } from '#lib/i18n/translate.ts';
import { catalog, type CatalogCard } from './catalog.ts';
import type { SectionDef } from '../form.ts';
import { settingsTabs } from '../tabs.ts';
import type { SearchEntry } from './types.ts';

const TEXT_LIMIT = 600;

/** A message in `locale` without the places a value would fill in ("auf {url}"). */
function say(locale: Locale, key: MessageKey | undefined): string {
	if (!key) return '';
	const text = translate(locale, key)
		.replace(/\{\w+\}/g, '')
		.replace(/\s+/g, ' ')
		.trim();
	return text.length > TEXT_LIMIT ? `${text.slice(0, TEXT_LIMIT - 1)}…` : text;
}

function formEntries(locale: Locale, tab: string, route: string, def: SectionDef): SearchEntry[] {
	const title = say(locale, def.title);
	const entries: SearchEntry[] = [
		{
			id: `card:${def.section}`,
			kind: 'card',
			tab,
			group: '',
			label: title,
			text: say(locale, def.description),
			keywords: '',
			path: `${route}#${def.section}-title`
		}
	];
	for (const field of def.fields) {
		// A heading only divides the form; a field the page does not label has nothing to find.
		if (field.kind === 'heading' || !field.label) continue;
		entries.push({
			id: `${def.section}.${field.name}`,
			kind: 'field',
			tab,
			group: title,
			label: say(locale, field.label),
			text: say(locale, field.help),
			keywords: (field.options ?? []).map((option) => say(locale, option.label)).join(' '),
			path: `${route}#${def.section}-${field.name}`
		});
	}
	return entries;
}

function cardEntry(locale: Locale, tab: string, route: string, card: CatalogCard): SearchEntry {
	return {
		id: `card:${card.anchor}`,
		kind: 'card',
		tab,
		group: '',
		label: say(locale, card.title),
		text: say(locale, card.text),
		keywords: (card.keywords ?? []).map((key) => say(locale, key)).join(' '),
		path: `${route}#${card.anchor}`
	};
}

/** The entries in the order of the tabs and of the page: what ties in a search keeps it. */
export function buildIndex(locale: Locale): SearchEntry[] {
	const entries: SearchEntry[] = [];
	for (const tab of settingsTabs) {
		const label = say(locale, tab.label);
		entries.push({
			id: `tab:${tab.route}`,
			kind: 'tab',
			tab: label,
			group: '',
			label,
			text: '',
			keywords: '',
			path: tab.route
		});
		for (const part of catalog[tab.route]) {
			if ('form' in part) entries.push(...formEntries(locale, label, tab.route, part.form));
			else entries.push(cardEntry(locale, label, tab.route, part.card));
		}
	}
	return entries;
}
