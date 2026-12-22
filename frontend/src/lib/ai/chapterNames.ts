import type { ChapterSuggestion } from '#lib/api/ai.ts';

export interface Applied {
	titles: string[];
	/** Indexes (from 1) whose field now holds a suggestion. */
	indexes: number[];
}

/**
 * The editor fields with the suggestions filled in. A field a person already changed keeps
 * what they typed: a suggestion only replaces the name it was made for.
 */
export function applySuggestions(
	titles: readonly string[],
	suggestions: readonly ChapterSuggestion[]
): Applied {
	const next = [...titles];
	const indexes: number[] = [];
	for (const suggestion of suggestions) {
		const position = suggestion.index - 1;
		if (position < 0 || position >= next.length) continue;
		if (next[position].trim() !== suggestion.current) continue;
		next[position] = suggestion.suggested;
		indexes.push(suggestion.index);
	}
	return { titles: next, indexes };
}
