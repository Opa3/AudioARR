/**
 * Which entries of the index fit what was typed, and where to mark it.
 *
 * Every typed word has to begin a word of the entry (a longer one may also sit inside a word);
 * capitals, accents and umlauts do not matter. The name of a field counts most, then its card
 * and its page, then the choices and the help text. Equal ones keep the order of the pages.
 */
import type { SearchEntry } from './types.ts';

const LETTER = /[\p{L}\p{N}]/u;
/** From this length a typed word may also sit inside a word ("pfad" finds "Speicherpfad"). */
const INSIDE_FROM = 3;

/** One character at a time, so that a position in the folded text is one in the original. */
function fold(text: string): string {
	let folded = '';
	for (const char of text.toLocaleLowerCase()) {
		folded += char === 'ß' ? 's' : char.normalize('NFD').replace(/\p{M}/gu, '');
	}
	return folded;
}

/** The words that were typed, folded. */
export function typedWords(query: string): string[] {
	return fold(query)
		.split(/[^\p{L}\p{N}]+/u)
		.filter(Boolean);
}

interface Field {
	text: string;
	weight: number;
}

function fields(entry: SearchEntry): Field[] {
	return [
		{ text: fold(entry.label), weight: 10 },
		{ text: fold(entry.group), weight: 6 },
		{ text: fold(entry.tab), weight: 4 },
		{ text: fold(entry.keywords), weight: 4 },
		{ text: fold(entry.text), weight: 3 }
	];
}

const prepared = new WeakMap<SearchEntry, Field[]>();

function preparedFields(entry: SearchEntry): Field[] {
	let found = prepared.get(entry);
	if (!found) {
		found = fields(entry);
		prepared.set(entry, found);
	}
	return found;
}

/** Whether `word` begins a word of `text`, sits inside one (long enough), or is not in it. */
function where(text: string, word: string): 'start' | 'inside' | null {
	let at = text.indexOf(word);
	let inside = false;
	while (at !== -1) {
		if (at === 0 || !LETTER.test(text[at - 1])) return 'start';
		inside = true;
		at = text.indexOf(word, at + 1);
	}
	return inside && word.length >= INSIDE_FROM ? 'inside' : null;
}

function score(entry: SearchEntry, words: readonly string[], whole: string): number | null {
	const parts = preparedFields(entry);
	let total = 0;
	for (const word of words) {
		let best = 0;
		for (const part of parts) {
			const hit = where(part.text, word);
			if (hit) best = Math.max(best, hit === 'start' ? part.weight : part.weight / 2);
		}
		if (best === 0) return null;
		total += best;
	}
	const label = parts[0].text;
	if (label === whole) total += 20;
	else if (label.startsWith(whole)) total += 8;
	return total;
}

export interface Hit<Entry extends SearchEntry = SearchEntry> {
	entry: Entry;
	score: number;
}

/** The entries that fit, the best first. Nothing typed: nothing found. */
export function searchEntries<Entry extends SearchEntry>(
	entries: readonly Entry[],
	query: string
): Hit<Entry>[] {
	const words = typedWords(query);
	if (words.length === 0) return [];
	const whole = words.join(' ');
	const hits: { hit: Hit<Entry>; index: number }[] = [];
	for (const [index, entry] of entries.entries()) {
		const value = score(entry, words, whole);
		if (value !== null) hits.push({ hit: { entry, score: value }, index });
	}
	return hits.sort((a, b) => b.hit.score - a.hit.score || a.index - b.index).map(({ hit }) => hit);
}

export interface Piece {
	text: string;
	marked: boolean;
}

/** `text` in pieces, those that the typed words hit marked (for `<mark>`). */
export function pieces(text: string, query: string): Piece[] {
	const folded = fold(text);
	if (folded.length !== text.length) return [{ text, marked: false }];
	const marks: boolean[] = Array.from({ length: text.length }, () => false);
	for (const word of typedWords(query)) {
		let at = folded.indexOf(word);
		while (at !== -1) {
			const start = at === 0 || !LETTER.test(folded[at - 1]);
			if (start || word.length >= INSIDE_FROM) marks.fill(true, at, at + word.length);
			at = folded.indexOf(word, at + 1);
		}
	}
	const result: Piece[] = [];
	let from = 0;
	for (let at = 1; at <= text.length; at++) {
		if (at === text.length || marks[at] !== marks[from]) {
			result.push({ text: text.slice(from, at), marked: marks[from] });
			from = at;
		}
	}
	return result.length > 0 ? result : [{ text, marked: false }];
}
