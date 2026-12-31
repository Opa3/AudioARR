/** Creating the book of a folder that Audible does not list. */

import type { CatalogHit, Language } from '#lib/api/catalog.ts';
import type { UnmatchedItem } from '#lib/api/inventory.ts';
import type { BookHit, OwnBookData } from '#lib/api/ownBooks.ts';

/** The fields of the form, as typed. */
export interface Draft {
	title: string;
	/** Separated by commas or semicolons. */
	authors: string;
	series: string;
	position: string;
	language: Language | '';
	isbn: string | null;
	publisher: string | null;
	cover_url: string | null;
	source: BookHit['source'] | null;
}

function words(text: string): string[] {
	const plain = text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
	return plain.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
}

/**
 * Whether one of the hits is the book looked for, not just another book of its author: it
 * carries the title of the folder, or its own title is part of what was searched.
 */
export function hasFittingHit(
	hits: Pick<CatalogHit, 'title' | 'subtitle'>[],
	folderTitle: string | null,
	query: string
): boolean {
	const wanted = words(folderTitle ?? '');
	const searched = words(query);
	return hits.some((hit) => {
		const full = words(`${hit.title} ${hit.subtitle ?? ''}`);
		const title = words(hit.title);
		return (
			(wanted.length > 0 && wanted.every((word) => full.includes(word))) ||
			(title.length > 0 && title.every((word) => searched.includes(word)))
		);
	});
}

export function draftFromItem(item: UnmatchedItem): Draft {
	return {
		title: item.title ?? '',
		authors: item.authors.join(', '),
		series: item.series[0]?.name ?? '',
		position: item.series[0]?.sequence ?? '',
		language: item.language ?? '',
		isbn: null,
		publisher: null,
		cover_url: null,
		source: null
	};
}

/** The book of the hit; series and volume of the folder count more than those of the hit. */
export function draftFromHit(hit: BookHit, item: UnmatchedItem): Draft {
	const folder = draftFromItem(item);
	return {
		title: hit.title,
		authors: hit.authors.length > 0 ? hit.authors.join(', ') : folder.authors,
		series: folder.series || (hit.series ?? ''),
		position: folder.position || (hit.position ?? ''),
		language: hit.language ?? folder.language,
		isbn: hit.isbn,
		publisher: hit.publisher,
		cover_url: hit.cover_url,
		source: hit.source
	};
}

/** What the server gets, `null` while title, author or language are missing. */
export function bookFromDraft(draft: Draft): OwnBookData | null {
	const title = draft.title.trim();
	const authors = draft.authors
		.split(/[,;]/)
		.map((name) => name.trim())
		.filter(Boolean);
	if (!title || authors.length === 0 || !draft.language) return null;
	const series = draft.series.trim() || null;
	return {
		title,
		authors,
		language: draft.language,
		series,
		position: series ? draft.position.trim() || null : null,
		isbn: draft.isbn,
		publisher: draft.publisher,
		cover_url: draft.cover_url,
		source: draft.source
	};
}
