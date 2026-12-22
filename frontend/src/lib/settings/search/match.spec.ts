import { describe, expect, it } from 'vitest';
import { pieces, searchEntries, typedWords } from './match.ts';
import type { SearchEntry } from './types.ts';

function entry(id: string, fields: Partial<SearchEntry> = {}): SearchEntry {
	return {
		id,
		kind: 'field',
		tab: 'Verbindungen',
		group: '',
		label: id,
		text: '',
		keywords: '',
		path: `/settings/connections#${id}`,
		...fields
	};
}

const ids = (entries: SearchEntry[], query: string): string[] =>
	searchEntries(entries, query).map((hit) => hit.entry.id);

describe('typedWords', () => {
	it('folds capitals, accents and umlauts', () => {
		expect(typedWords('  Hörbücher  Größe, KI ')).toEqual(['horbucher', 'grose', 'ki']);
	});

	it('has nothing for an empty query', () => {
		expect(typedWords('  ,. ')).toEqual([]);
	});
});

describe('searchEntries', () => {
	const entries = [
		entry('qbit.category', { label: 'Kategorie', group: 'qBittorrent' }),
		entry('sab.category', { label: 'Kategorie', group: 'SABnzbd (Usenet)' }),
		entry('qbit.path', {
			label: 'Speicherpfad',
			group: 'qBittorrent',
			text: 'Wohin geladen wird.'
		}),
		entry('tab:ai', { kind: 'tab', label: 'KI', tab: 'KI' }),
		entry('ai.provider', { label: 'Anbieter', group: 'KI', tab: 'KI' }),
		entry('lib.mode', {
			label: 'Übertragungsart',
			group: 'Bibliothek',
			keywords: 'Hardlink Kopieren'
		})
	];

	it('finds nothing for nothing', () => {
		expect(searchEntries(entries, '')).toEqual([]);
		expect(searchEntries(entries, '  ')).toEqual([]);
	});

	it('finds by the label, whatever the case', () => {
		expect(ids(entries, 'KATEGORIE')).toEqual(['qbit.category', 'sab.category']);
	});

	it('needs every typed word', () => {
		expect(ids(entries, 'kategorie sabnzbd')).toEqual(['sab.category']);
		expect(ids(entries, 'kategorie gibtesnicht')).toEqual([]);
	});

	it('finds an umlaut typed without it, and the other way round', () => {
		expect(ids(entries, 'ubertragungsart')).toEqual(['lib.mode']);
		expect(ids(entries, 'Übertragung')).toEqual(['lib.mode']);
	});

	it('finds a word inside a longer one only from three letters', () => {
		expect(ids(entries, 'pfad')).toEqual(['qbit.path']);
		expect(ids(entries, 'fa')).toEqual([]);
	});

	it('finds by the choices of a selection and by the help', () => {
		expect(ids(entries, 'hardlink')).toEqual(['lib.mode']);
		expect(ids(entries, 'wohin')).toEqual(['qbit.path']);
	});

	it('puts the page named like the query first, then what is on it', () => {
		expect(ids(entries, 'ki')).toEqual(['tab:ai', 'ai.provider']);
	});

	it('puts a name in the label before one in the card or the help', () => {
		const found = ids(
			[
				entry('help', { label: 'Nichts', text: 'Hat mit Kategorie zu tun.' }),
				entry('group', { label: 'Nichts', group: 'Kategorie' }),
				entry('label', { label: 'Kategorie' })
			],
			'kategorie'
		);
		expect(found).toEqual(['label', 'group', 'help']);
	});

	it('keeps the order of the pages for equal hits', () => {
		const same = [entry('b', { label: 'Adresse' }), entry('a', { label: 'Adresse' })];
		expect(ids(same, 'adresse')).toEqual(['b', 'a']);
	});
});

describe('pieces', () => {
	const marked = (text: string, query: string): string[] =>
		pieces(text, query)
			.filter((piece) => piece.marked)
			.map((piece) => piece.text);

	it('marks what was typed, whatever the case and accents', () => {
		expect(pieces('Übertragungsart', 'ubertrag')).toEqual([
			{ text: 'Übertrag', marked: true },
			{ text: 'ungsart', marked: false }
		]);
	});

	it('marks every word and every place', () => {
		expect(marked('Kategorie der Kategorie', 'kategorie')).toEqual(['Kategorie', 'Kategorie']);
		expect(marked('Adresse des Servers', 'server adr')).toEqual(['Adr', 'Server']);
	});

	it('marks a short word only at the start of a word', () => {
		expect(marked('Kategorie in Kiel', 'ki')).toEqual(['Ki']);
	});

	it('gives the text back whole when nothing fits', () => {
		expect(pieces('Adresse', 'xyz')).toEqual([{ text: 'Adresse', marked: false }]);
		expect(pieces('', 'xyz')).toEqual([{ text: '', marked: false }]);
	});
});
